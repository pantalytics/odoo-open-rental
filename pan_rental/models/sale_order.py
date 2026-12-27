# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import format_datetime

from ..tools import to_utc, to_wall

STATUS = [
    ("draft", "Quotation"),
    ("sent", "Quotation Sent"),
    ("pickup", "Reserved"),
    ("return", "Picked-up"),
    ("returned", "Returned"),
    ("cancel", "Cancelled"),
]
PERIOD = {"pan_rental_start", "pan_rental_stop"}


class SaleOrder(models.Model):
    """A rental is a sales order with a period."""

    _inherit = "sale.order"

    pan_is_rental = fields.Boolean(string="Rental", readonly=True, index=True)
    pan_rental_start = fields.Datetime(
        string="Pick-up",
        copy=False,
        tracking=True,
        index="btree_not_null",
        default=lambda self: self._pan_default_start(),
    )
    pan_rental_stop = fields.Datetime(
        string="Return",
        copy=False,
        tracking=True,
        index="btree_not_null",
        default=lambda self: self._pan_default_stop(),
    )
    pan_rental_duration = fields.Char(
        string="Duration", compute="_compute_pan_rental_duration"
    )
    pan_is_due = fields.Boolean(
        string="Due",
        compute="_compute_pan_is_late",
        search="_search_pan_is_due",
        help="The moment has passed, and the margin of the company not yet.",
    )
    pan_is_cart = fields.Boolean(
        string="Cart",
        compute="_compute_pan_is_cart",
        search="_search_pan_is_cart",
        help="Somebody is still choosing on the website.",
    )
    pan_rental_status = fields.Selection(
        STATUS,
        string="Rental Status",
        compute="_compute_pan_rental_status",
        store=True,
        tracking=True,
    )
    pan_next_action_date = fields.Datetime(
        string="Next Pick-up or Return",
        compute="_compute_pan_rental_status",
        store=True,
        index="btree_not_null",
    )
    pan_can_pickup = fields.Boolean(compute="_compute_pan_rental_status", store=True)
    pan_can_return = fields.Boolean(compute="_compute_pan_rental_status", store=True)
    pan_is_late = fields.Boolean(
        string="Late",
        compute="_compute_pan_is_late",
        search="_search_pan_is_late",
        help="Not picked up or returned in time, also not within the margin of the company.",
    )
    pan_hold_until = fields.Datetime(
        string="Held Until",
        copy=False,
        readonly=True,
        help="The goods are kept until then while the customer pays.",
    )

    _pan_check_period = models.Constraint(
        "CHECK(pan_is_rental IS NOT TRUE OR pan_rental_stop > pan_rental_start)",
        "The return has to be after the pick-up.",
    )

    # ---------------------------------------------------------------------------------------------- defaults

    def _pan_default_start(self):
        if not self.env.context.get("default_pan_is_rental"):
            return False
        now = fields.Datetime.now()
        return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)

    def _pan_default_stop(self):
        start = self.env.context.get("default_pan_rental_start")
        start = fields.Datetime.to_datetime(start) or self._pan_default_start()
        return start and start + timedelta(days=1)

    @api.constrains("pan_is_rental", "pan_rental_start", "pan_rental_stop")
    def _check_pan_period(self):
        for order in self:
            if order.pan_is_rental and not (
                order.pan_rental_start and order.pan_rental_stop
            ):
                raise ValidationError(
                    self.env._("A rental needs a pick-up and a return.")
                )

    # ----------------------------------------------------------------------------------------------- compute

    @api.depends("pan_rental_start", "pan_rental_stop")
    def _compute_pan_rental_duration(self):
        for order in self:
            start, stop = order.pan_rental_start, order.pan_rental_stop
            if not start or not stop or stop <= start:
                order.pan_rental_duration = False
                continue
            hours = (stop - start).total_seconds() / 3600
            order.pan_rental_duration = order._pan_format_hours(hours)

    def _pan_format_hours(self, hours):
        """ "2 days, 3 hours"."""
        minutes = round(hours * 60)
        days, minutes = divmod(minutes, 24 * 60)
        hours, minutes = divmod(minutes, 60)
        parts = []
        if days:
            parts.append(
                self.env._("1 day") if days == 1 else self.env._("%s days", days)
            )
        if hours:
            parts.append(
                self.env._("1 hour") if hours == 1 else self.env._("%s hours", hours)
            )
        if minutes:
            parts.append(self.env._("%s minutes", minutes))
        return ", ".join(parts)

    def _pan_format_period(self):
        """The period in the customer's language, by the clock of the company."""
        self.ensure_one()
        lang, tz = self._get_lang(), self.company_id._pan_get_rental_tz()
        return tuple(
            format_datetime(self.env, moment, tz=tz, dt_format="short", lang_code=lang)
            for moment in (self.pan_rental_start, self.pan_rental_stop)
        )

    def _pan_get_rental_lines(self):
        return self.order_line.filtered(
            lambda line: line.pan_is_rental and not line.display_type
        )

    @api.depends(
        "state",
        "pan_is_rental",
        "pan_rental_start",
        "pan_rental_stop",
        "order_line.pan_is_rental",
        "order_line.product_uom_qty",
        "order_line.pan_qty_out",
        "order_line.pan_qty_returned",
        "order_line.pan_qty_lost",
        "order_line.product_id.type",
        "order_line.product_id.pan_service_pickup",
        "order_line.product_id.pan_deposit",
    )
    def _compute_pan_rental_status(self):
        for order in self:
            lines = order._pan_get_rental_lines()
            confirmed = order.pan_is_rental and order.state == "sale"
            waiting = confirmed and any(
                line._pan_get_open("pickup") > 0 for line in lines
            )
            out = confirmed and any(line.pan_qty_out > 0 for line in lines)
            order.pan_can_pickup = waiting
            order.pan_can_return = out
            if not order.pan_is_rental:
                order.pan_rental_status = False
            elif order.state != "sale":
                order.pan_rental_status = order.state
            elif order._pan_goes_by_clock():
                order.pan_rental_status = order._pan_get_clock_status()
            else:
                picked = any(line._pan_get_picked() > 0 for line in lines)
                order.pan_rental_status = (
                    "pickup"
                    if waiting or not picked
                    else "return"
                    if out
                    else "returned"
                )
            order.pan_next_action_date = (
                order.pan_rental_start
                if waiting
                else order.pan_rental_stop
                if out
                else False
            )

    @api.depends(
        "pan_can_pickup",
        "pan_can_return",
        "pan_rental_start",
        "pan_rental_stop",
        "company_id.pan_late_margin_hours",
    )
    def _compute_pan_is_late(self):
        """The moment has passed: due within the margin of the company, late after it."""
        now = fields.Datetime.now()
        for order in self:
            moments = [
                moment
                for open_, moment in (
                    (order.pan_can_pickup, order.pan_rental_start),
                    (order.pan_can_return, order.pan_rental_stop),
                )
                if open_ and moment < now
            ]
            margin = order.company_id._pan_get_late_margin()
            order.pan_is_late = any(moment < now - margin for moment in moments)
            order.pan_is_due = bool(moments) and not order.pan_is_late

    @api.model
    def _pan_get_passed_domain(self, get_moment):
        """Open orders whose moment was before ``get_moment(company)``."""
        companies = self.env["res.company"].sudo().search([])
        return Domain.OR(
            Domain("company_id", "=", company.id)
            & (
                Domain("pan_can_pickup", "=", True)
                & Domain("pan_rental_start", "<", get_moment(company))
                | Domain("pan_can_return", "=", True)
                & Domain("pan_rental_stop", "<", get_moment(company))
            )
            for company in companies
        )

    @api.model
    def _search_pan_is_late(self, operator, value):
        if operator != "in":
            return NotImplemented
        now = fields.Datetime.now()
        return self._pan_get_passed_domain(
            lambda company: now - company._pan_get_late_margin()
        )

    @api.model
    def _search_pan_is_due(self, operator, value):
        if operator != "in":
            return NotImplemented
        now = fields.Datetime.now()
        return self._pan_get_passed_domain(
            lambda company: now
        ) & ~self._search_pan_is_late("in", [True])

    def _compute_pan_is_cart(self):
        self.pan_is_cart = False

    @api.model
    def _search_pan_is_cart(self, operator, value):
        return NotImplemented if operator != "in" else Domain.FALSE

    @api.onchange("pan_rental_start")
    def _onchange_pan_rental_start(self):
        """Another start moves the return along, so that a rental does not end before it starts."""
        start, stop = self.pan_rental_start, self.pan_rental_stop
        if start and stop and stop <= start:
            before = self._origin.pan_rental_start, self._origin.pan_rental_stop
            length = before[1] - before[0] if all(before) else timedelta(days=1)
            self.pan_rental_stop = start + length

    @api.onchange("pan_rental_start", "pan_rental_stop")
    def _onchange_pan_period(self):
        if self.pan_is_rental and self._pan_get_rental_lines().filtered(
            lambda line: line._pan_has_manual_price()
        ):
            self.show_update_pricelist = True

    # -------------------------------------------------------------------------------------------------- crud

    def write(self, vals):
        rentals = self.filtered("pan_is_rental")
        if "pan_is_rental" in vals and any(
            order.pan_is_rental != bool(vals["pan_is_rental"])
            and order.state != "draft"
            for order in self
        ):
            raise UserError(self.env._("Only a quotation can become a rental."))
        before, prices = {}, {}
        if rentals and PERIOD & vals.keys():
            prices = {
                line: line._pan_get_auto_price()
                for line in rentals._pan_get_rental_lines()
                if line._pan_has_manual_price() and line._pan_is_fixed()
            }
            before = {
                order: (order.pan_rental_start, order.pan_rental_stop)
                for order in rentals
            }
        # Period, warehouse and lines are looked at together, after the last of them.
        takes = {"state", "warehouse_id", "order_line", *PERIOD} & vals.keys()
        promised = rentals._pan_get_promised() if takes else {}
        later = tuple(order.id for order in promised)
        result = super(
            SaleOrder, self.with_context(pan_take_later=later) if later else self
        ).write(vals)
        moved = rentals.filtered(
            lambda order: (
                order in before
                and before[order] != (order.pan_rental_start, order.pan_rental_stop)
            )
        )
        moved._pan_check_moved(before)
        moved._pan_drop_hold()
        moved._pan_get_rental_lines()._pan_refresh_price()
        moved._pan_charge_longer(prices)
        if vals.get("state") == "sale":
            self.filtered("pan_is_rental")._pan_check_prices()
            self.order_line._pan_check_deposit_account()
        if "locked" in vals and not vals["locked"]:
            rentals._pan_get_rental_lines()._pan_settle_price()
            rentals._pan_settle_deposit()
        if takes:
            self._pan_take_free(promised)
        if "pan_is_rental" in vals:
            self.order_line._pan_make_deposit()
        if "state" in vals:
            self._pan_settle_deposit()
        return result

    def _pan_check_moved(self, before):
        for order in self:
            if order.locked:
                raise UserError(
                    self.env._(
                        "%s is locked. Unlock it to change the period.", order.name
                    )
                )
            if order.state == "cancel":
                raise UserError(self.env._("%s is cancelled.", order.name))
            if before[order][0] != order.pan_rental_start and any(
                line._pan_get_picked() > 0 for line in order._pan_get_rental_lines()
            ):
                raise UserError(
                    self.env._(
                        "%s is picked up already: only the return can change.",
                        order.name,
                    )
                )

    def _get_copiable_order_lines(self):
        """Late costs and what a longer rental cost belong to the order they were made for."""
        return (
            super()
            ._get_copiable_order_lines()
            .filtered(lambda line: not line.pan_cost_of_id)
        )

    def copy_data(self, default=None):
        default = dict(default or {})
        vals_list = super().copy_data(default=default)
        now = fields.Datetime.now()
        for order, vals in zip(self, vals_list):
            if not order.pan_is_rental or PERIOD & default.keys():
                continue
            start, stop = order.pan_rental_start, order.pan_rental_stop
            if start < now:
                # The same time on the clock, on the first day to come. A clock that was set back can take a day more.
                days = (now - start).days
                tz = order.company_id._pan_get_rental_tz()
                period = to_wall(start, tz), to_wall(stop, tz)
                while start < now:
                    days += 1
                    start, stop = (
                        to_utc(wall + timedelta(days=days), tz) for wall in period
                    )
            vals.update(pan_rental_start=start, pan_rental_stop=stop)
        return vals_list

    def action_draft(self):
        self.filtered("pan_is_rental").pan_hold_until = False
        return super().action_draft()

    def _action_cancel(self):
        for order in self.filtered("pan_is_rental"):
            if any(
                line._pan_get_picked() > 0 for line in order._pan_get_rental_lines()
            ):
                raise UserError(
                    self.env._(
                        "%s was picked up, so it cannot be cancelled. Undo the pick-up if it did not happen, "
                        "or make a credit note.",
                        order.name,
                    )
                )
        return super()._action_cancel()

    # ------------------------------------------------------------------------------------------------ prices

    def action_pan_new_prices(self):
        """Prices that came after the order; one typed by hand stays."""
        lines = self._pan_get_rental_lines()
        lines.filtered(lambda line: line._pan_has_new_price())._pan_refresh_price()

    def _pan_check_prices(self):
        for order in self:
            if not any(
                line.product_uom_qty > 0 for line in order._pan_get_rental_lines()
            ):
                raise UserError(
                    self.env._("%s: add what is rented out first.", order.name)
                )
        for line in self._pan_get_rental_lines():
            if not line.price_unit and not line.pan_rental_price_id:
                raise UserError(
                    self.env._(
                        "%s has no rental price. Set one on the product, or type a price on the order.",
                        line.product_id.display_name,
                    )
                )
            if line._pan_has_new_price():
                raise UserError(line._pan_format_new_price())

    def _pan_charge_longer(self, before):
        """A longer rental after the invoice: what was invoiced stays, the difference is a line of its own."""
        for line in self.filtered(lambda o: o.state == "sale")._pan_get_rental_lines():
            if line.pan_fixed_price or line._pan_is_fixed():
                line._pan_charge_longer(before.get(line, 0.0))

    def _recompute_prices(self):
        self._pan_get_rental_lines()._pan_settle_price(force=True)
        result = super()._recompute_prices()
        self.order_line._pan_make_deposit(refresh=True)
        return result

    def _pan_prepare_cost_line(self, line, kind, name, price_unit, quantity):
        product = self.company_id._pan_get_cost_product()
        return {
            "order_id": self.id,
            "product_id": product.id,
            "name": name,
            "product_uom_qty": quantity,
            "price_unit": price_unit,
            "pan_is_rental": False,
            "pan_cost_of_id": line.id,
            "pan_cost_kind": kind,
            "sequence": line.sequence,
        }

    # ----------------------------------------------------------------------------------------------- catalog

    def _get_product_catalog_domain(self):
        domain = super()._get_product_catalog_domain()
        if not self.pan_is_rental:
            return domain
        return Domain("pan_rent_ok", "=", True) & Domain(
            "company_id", "in", [*self.company_id.parent_ids.ids, False]
        )

    def _get_product_catalog_order_data(self, products, **kwargs):
        data = super()._get_product_catalog_order_data(products, **kwargs)
        if self.pan_is_rental:
            for product in products.filtered("pan_rent_ok"):
                price = self._pan_get_total(product)
                if price is not None:
                    data[product.id]["price"] = price
        return data

    def _pan_get_total(self, product):
        """What one piece costs on this order, None without a price."""
        self.ensure_one()
        return product._pan_get_rental_total(
            self.pan_rental_start,
            self.pan_rental_stop,
            self.pricelist_id,
            self.company_id._pan_get_rental_tz(),
            self.currency_id,
            self.company_id,
            self.date_order,
        )

    # ----------------------------------------------------------------------------------------------- actions

    def action_pan_handovers(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Pick-ups and Returns"),
            "res_model": "pan.rental.handover",
            "view_mode": "list",
            "domain": [("order_id", "=", self.id)],
        }
