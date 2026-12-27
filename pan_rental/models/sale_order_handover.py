# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from markupsafe import Markup

from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL

from ..tools import format_quantity


class SaleOrder(models.Model):
    """Pick-up and return."""

    _inherit = "sale.order"

    pan_handover_count = fields.Integer(compute="_compute_pan_handover_count")

    def _compute_pan_handover_count(self):
        counts = dict(
            self.env["pan.rental.handover"]
            .sudo()
            ._read_group([("order_id", "in", self.ids)], ["order_id"], ["__count"])
        )
        for order in self:
            order.pan_handover_count = counts.get(order, 0)

    def action_pan_pickup(self):
        return self._pan_open_handover("pickup", self.env._("Pick Up"))

    def action_pan_return(self):
        return self._pan_open_handover("return", self.env._("Return"))

    def _pan_open_handover(self, kind, title):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": title,
            "res_model": "pan.rental.handover.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_order_id": self.id, "default_kind": kind},
        }

    def _pan_lock_handover(self):
        """One pick-up or return of an order at a time. Who comes second at the same moment is run again by Odoo, and
        then sees what the first did."""
        self.check_access("write")
        self.env.flush_all()
        # Written, not only locked: a transaction that started earlier has to notice.
        self.env.cr.execute(
            SQL(
                "UPDATE sale_order SET write_date = write_date WHERE id IN %s",
                tuple(self.ids),
            )
        )
        self.env.invalidate_all()

    def _pan_hand_over(self, kind, items, date=None, charge_late=True):
        """Writes a pick-up, a return, or what does not come back.

        :param items: ``[(order line, quantity, extra values)]``, the quantity in the unit of the product
        :param date: when, not in the future; now by default
        """
        self.ensure_one()
        self._pan_lock_handover()
        now = fields.Datetime.now()
        date = date or now
        if date > now:
            raise UserError(self.env._("The date is in the future."))
        if self.state != "sale":
            raise UserError(self.env._("%s is not confirmed.", self.name))
        asked = {}
        for line, quantity, __ in items:
            if line.order_id != self or not line.pan_is_rental:
                raise UserError(self.env._("This is not rented on %s.", self.name))
            asked[line] = asked.get(line, 0.0) + quantity
        if not items or any(quantity <= 0 for __, quantity, ___ in items):
            raise UserError(self.env._("Fill in how many."))
        for line, quantity in asked.items():
            there = line._pan_get_open(kind)
            if line.product_id.uom_id.compare(quantity, there) > 0:
                text = (
                    self.env._("%(product)s: %(count)s to pick up.")
                    if kind == "pickup"
                    else self.env._("%(product)s: %(count)s are away.")
                )
                raise UserError(
                    text
                    % {
                        "product": line.product_id.display_name,
                        "count": format_quantity(self.env, max(there, 0)),
                    }
                )
        if kind == "pickup":
            self._pan_check_early(asked, now)
        else:
            for line in asked:
                first = min(
                    line.pan_handover_ids.filtered(
                        lambda h: h.kind == "pickup" and not h.undone
                    ).mapped("date")
                )
                if date < first:
                    raise UserError(
                        self.env._("The return is before the pick-up of %s.")
                        % line.product_id.display_name
                    )
        handovers = (
            self.env["pan.rental.handover"]
            .sudo()
            .create(
                [
                    {
                        "order_line_id": line.id,
                        "kind": kind,
                        "date": date,
                        "quantity": quantity,
                        "user_id": self.env.uid,
                        **extra,
                    }
                    for line, quantity, extra in items
                ]
            )
        )
        if kind == "return" and charge_late:
            for line, quantity in asked.items():
                late = self._pan_charge_late(line, quantity, date)
                handovers.filtered(
                    lambda handover, line=line: handover.order_line_id == line
                ).late_line_id = late
        if kind == "lost":
            for handover in handovers:
                handover._pan_take_off()
        self._pan_settle_deposit()
        self._pan_log_handover(handovers)
        return handovers

    def _pan_check_early(self, asked, now):
        """Taken along before the period starts: somebody else may have them until then."""
        if now >= self.pan_rental_start or now >= self.pan_rental_stop:
            return
        needs = {}
        for line, quantity in asked.items():
            needs[line.product_id] = needs.get(line.product_id, 0.0) + (
                quantity + line._pan_get_out()
            )
        products = self.env["product.product"].union(*needs)
        self.env["pan.rental.guard"].sudo()._take(products)
        free = products._pan_get_free(
            now,
            self.pan_rental_stop,
            self.company_id,
            self._pan_get_warehouse(),
            order=self,
        )
        problems = [
            self._pan_format_shortage(product, need, max(free[product], 0.0))
            for product, need in needs.items()
            if free[product] is not None
            and product.uom_id.compare(need, free[product]) > 0
        ]
        if problems:
            raise UserError(
                "\n".join([self.env._("Not free before the period starts."), *problems])
            )

    def _pan_get_late_hours(self, date):
        """How late a return on ``date`` is, nothing within the margin."""
        self.ensure_one()
        if not self.pan_rental_stop:
            return 0.0
        hours = (date - self.pan_rental_stop).total_seconds() / 3600
        margin = self.company_id._pan_get_late_margin().total_seconds() / 3600
        return hours if hours > margin else 0.0

    def _pan_get_late_price(self, line, date):
        """Per piece."""
        return line.product_id._pan_get_late_costs(
            self._pan_get_late_hours(date), self.currency_id, self.company_id
        )

    def _pan_charge_late(self, line, quantity, date):
        price = self._pan_get_late_price(line, date)
        if self.currency_id.is_zero(price):
            return self.env["sale.order.line"]
        customer = self.with_context(lang=self._get_lang())
        name = customer.env._(
            "Late: %(product)s, %(time)s",
            product=line.product_id.with_context(
                lang=self._get_lang(), display_default_code=False
            ).display_name,
            time=customer._pan_format_hours(self._pan_get_late_hours(date)),
        )
        vals = self._pan_prepare_cost_line(line, "late", name, price, quantity)
        return self.env["sale.order.line"].create([vals])

    def _pan_charge_lost(self, line, quantity, price):
        """What a customer pays for pieces that do not come back."""
        if self.currency_id.is_zero(price):
            return self.env["sale.order.line"]
        lang = self._get_lang()
        name = self.with_context(lang=lang).env._(
            "Not returned: %s",
            line.product_id.with_context(
                lang=lang, display_default_code=False
            ).display_name,
        )
        vals = self._pan_prepare_cost_line(line, "lost", name, price, quantity)
        vals["tax_ids"] = [(6, 0, line.tax_ids.ids)]
        return self.env["sale.order.line"].create([vals])

    def _pan_get_lost_price(self, product):
        """What we propose for a piece that does not come back: its sales price."""
        return product.currency_id._convert(
            product.lst_price, self.currency_id, self.company_id, fields.Date.today()
        )

    def _pan_tell_short(self, short, following):
        """Says whose order is short because of what was done with these, and then does ``following``."""
        names = ", ".join(short.mapped("name"))
        for order in self:
            order.message_post(body=self.env._("Short because of this: %s", names))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "warning",
                "message": self.env._("Not enough free any more for %s.", names),
                "sticky": True,
                "next": following,
            },
        }

    def _pan_log_handover(self, handovers, undone=False):
        titles = {
            ("pickup", False): self.env._("Picked up"),
            ("return", False): self.env._("Returned"),
            ("lost", False): self.env._("Not coming back"),
            ("lost", True): self.env._("It comes back after all"),
            ("pickup", True): self.env._("Pick-up undone"),
            ("return", True): self.env._("Return undone"),
        }
        rows = Markup().join(
            Markup("<li>%s × %s</li>")
            % (
                format_quantity(
                    self.env, handover.product_uom_id.round(handover.quantity)
                ),
                handover._pan_describe(),
            )
            for handover in handovers.sudo()
        )
        self.message_post(
            body=Markup("%s<ul>%s</ul>") % (titles[handovers[0].kind, undone], rows)
        )


class RentalHandover(models.Model):
    _inherit = "pan.rental.handover"

    def _pan_describe(self):
        self.ensure_one()
        return self.product_id.display_name
