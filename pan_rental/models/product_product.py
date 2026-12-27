# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import api, fields, models
from odoo.fields import Domain

from ..tools import Use, count_periods, late_costs, most_at_once

# A piece that is not back in time is not promised to anybody for this long.
LATE_AWAY = timedelta(hours=24)


class ProductProduct(models.Model):
    _inherit = "product.product"

    pan_rental_pieces = fields.Float(
        string="Pieces for Rent",
        company_dependent=True,
        digits="Product Unit",
        help="How many there are, also those that are away. 0: not counted.",
    )
    pan_none_left = fields.Boolean(
        string="None Left",
        company_dependent=True,
        help="The last one did not come back. Off: not counted again.",
    )

    @api.onchange("pan_rent_ok", "type")
    def _onchange_unit_of_rental(self):
        for product in self:
            product.uom_id = product.product_tmpl_id._pan_get_rental_unit()

    # ------------------------------------------------------------------------------------------------- price

    def _pan_get_rental_price(self, start, stop, pricelist, tz):
        """The price that wins for this variant and period: ``(price record, how many of its periods)``.

        The pricelist goes before prices without one, a price that names the variant before one for all of them. Of
        what is left the lowest total wins.
        """
        self.ensure_one()
        none = self.env["pan.rental.price"].sudo(), 0
        if not start or not stop or stop <= start:
            return none
        prices = self.product_tmpl_id.sudo().pan_rental_price_ids.filtered(
            lambda price: (
                (not price.product_ids or self._origin in price.product_ids._origin)
                and (not price.pricelist_id or price.pricelist_id == pricelist._origin)
                and price.period_id
            )
        )
        prices = prices.filtered("pricelist_id") or prices
        prices = prices.filtered("product_ids") or prices
        best = none
        for price in prices:
            count = count_periods(start, stop, price.period_id, tz)
            total = price.price * count
            if not best[0] or (total, count) < (best[0].price * best[1], best[1]):
                best = price, count
        return best

    def _pan_get_rental_total(
        self, start, stop, pricelist, tz, currency, company, date=None
    ):
        """What one piece costs for the whole period in ``currency``, or None without a price."""
        price, count = self._pan_get_rental_price(start, stop, pricelist, tz)
        if not price:
            return None
        return price.currency_id._convert(
            price.price * count,
            currency or price.currency_id,
            company,
            date or fields.Date.today(),
            round=False,
        )

    def _pan_get_late_costs(self, hours, currency, company):
        """What one piece costs that is ``hours`` late."""
        self.ensure_one()
        costs = late_costs(
            hours, self.sudo().pan_late_price_day, self.sudo().pan_late_price_hour
        )
        return self.currency_id._convert(costs, currency, company, fields.Date.today())

    # -------------------------------------------------------------------------------------------------- free

    def _pan_get_pieces(self, company, warehouse=False):
        """How many pieces there are, also those that are away, per product. None: not counted."""
        result = {}
        for product in self:
            own = product.with_company(company).sudo()
            result[product] = own.pan_rental_pieces or (
                0.0 if own.pan_none_left else None
            )
        return result

    def _pan_is_in_shop(self):
        """Whether it is counted per shop, so that another shop is a new promise."""
        return False

    def write(self, vals):
        if vals.get("pan_rental_pieces") and "pan_none_left" not in vals:
            # New ones: from now on 0 means not counted again.
            vals = {**vals, "pan_none_left": False}
        return super().write(vals)

    def _pan_may_set_pieces(self):
        return self.has_access("write")

    def _pan_action_set_pieces(self):
        """Where somebody says how many there are."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": "product.product",
            "res_id": self.id,
            "view_mode": "form",
            "views": [
                (self.env.ref("product.product_variant_easy_edit_view").id, "form")
            ],
            "target": "new",
        }

    def _pan_take_off(self, quantity, company):
        """Pieces that are gone for good; below zero: that are there after all."""
        self.ensure_one()
        own = self.with_company(company).sudo()
        if own.pan_rental_pieces or own.pan_none_left:
            pieces = own.uom_id.round(max(own.pan_rental_pieces - quantity, 0.0))
            own.write({"pan_rental_pieces": pieces, "pan_none_left": not pieces})

    @api.model
    def _pan_get_away_domain(self, company, warehouse=False):
        """The order lines that keep pieces: confirmed, or being paid right now."""
        now = fields.Datetime.now()
        return Domain(
            [
                ("pan_is_rental", "=", True),
                ("company_id", "=", company.id),
                "|",
                ("state", "=", "sale"),
                "&",
                ("state", "in", ("draft", "sent")),
                ("order_id.pan_hold_until", ">", now),
            ]
        )

    def _pan_get_away(self, start, stop, company, warehouse=False):
        """What takes pieces between ``start`` and ``stop``, of every order in the company:
        ``{product: [Use]}``, in the unit of the product."""
        away = {product: [] for product in self}
        if not self:
            return away
        now = fields.Datetime.now()
        preparation = max(self.sudo().mapped("pan_preparation_hours"), default=0)
        domain = self._pan_get_away_domain(company, warehouse) & Domain(
            [
                ("product_id", "in", self.ids),
                # What is with a customer counts from now, also when its period is still to come.
                "|",
                ("pan_qty_out", ">", 0),
                "&",
                ("pan_rental_start", "<", stop + timedelta(hours=preparation)),
                ("pan_rental_stop", ">", start),
            ]
        )
        for line in self.env["sale.order.line"].sudo().search(domain):
            product = line.product_id.with_env(self.env)
            begin = line.pan_rental_start - timedelta(
                hours=line.product_id.pan_preparation_hours
            )
            waiting = line._pan_get_waiting()
            if waiting > 0 and line.pan_rental_stop > start:
                away[product].append(
                    Use(
                        begin,
                        line.pan_rental_stop,
                        waiting,
                        line.order_id,
                        line._pan_get_lots("pickup"),
                    )
                )
            if line.pan_qty_out > 0:
                until = line.pan_rental_stop
                if until < now:
                    until = now + LATE_AWAY
                # Taken along before the period starts counts from then.
                away[product].append(
                    Use(
                        min(begin, now),
                        until,
                        line._pan_get_out(),
                        line.order_id,
                        line._pan_get_lots("return"),
                    )
                )
        return away

    def _pan_get_free(self, start, stop, company, warehouse=False, order=None):
        """How many pieces are free all the time between ``start`` and ``stop``, per product. None: not counted.

        :param order: this order does not count, it is the one asking
        """
        pieces = self._pan_get_pieces(company, warehouse)
        counted = self.filtered(lambda product: pieces[product] is not None)
        away = {}
        if counted:
            preparation = max(counted.sudo().mapped("pan_preparation_hours"))
            away = counted._pan_get_away(
                start - timedelta(hours=preparation), stop, company, warehouse
            )
        return {
            product: product._pan_count_free(
                pieces[product], away.get(product, ()), start, stop, order
            )
            for product in self
        }

    @staticmethod
    def _pan_drop_own(away, order):
        """Without what the order has that is asking."""
        asking = order._origin if order else None
        return [use for use in away if not asking or use.order != asking]

    def _pan_count_free(self, pieces, away, start, stop, order=None):
        self.ensure_one()
        if pieces is None:
            return None
        begin = start - timedelta(hours=self.sudo().pan_preparation_hours)
        uses = [use[:3] for use in self._pan_drop_own(away, order)]
        return pieces - most_at_once(uses, begin, stop)
