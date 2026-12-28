# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import api, fields, models
from odoo.addons.pan_rental.models.sale_order import PERIOD
from odoo.addons.pan_rental.tools import format_quantity
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import formatLang

COLORS = {"draft": 0, "sent": 0, "pickup": 4, "return": 3, "returned": 10}
DUE = 2
LATE = 1


class Before(dict):
    """An order before a drag, in the context. A class of ours, so that no browser can send one."""


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    pan_schedule_partner_id = fields.Many2one(
        "res.partner",
        string="For",
        compute="_compute_pan_schedule_partner_id",
        inverse="_inverse_pan_schedule_partner_id",
    )
    pan_schedule_color = fields.Integer(compute="_compute_pan_schedule")
    pan_schedule_warning = fields.Boolean(
        string="Late or Short", compute="_compute_pan_schedule"
    )
    pan_schedule_quantity = fields.Char(
        string="Pieces", compute="_compute_pan_schedule_text"
    )
    pan_schedule_return = fields.Datetime(
        string="Agreed Return",
        compute="_compute_pan_schedule_text",
        help="Of pieces that are late: their bar runs on to now.",
    )
    pan_schedule_free = fields.Char(string="Free", compute="_compute_pan_schedule_free")

    pan_schedule_price = fields.Char(
        string="Price", compute="_compute_pan_schedule_price", compute_sudo=True
    )

    @api.depends("order_id.partner_id")
    def _compute_pan_schedule_partner_id(self):
        for line in self:
            line.pan_schedule_partner_id = line.order_id.partner_id

    def _inverse_pan_schedule_partner_id(self):
        """The customer is on the order. A new line gets its order in ``create``."""

    @api.depends(
        "order_id.pan_is_late",
        "order_id.pan_is_due",
        "order_id.pan_is_short",
        "pan_rental_status",
        "state",
    )
    def _compute_pan_schedule(self):
        for line in self:
            order = line.order_id
            line.pan_schedule_warning = order.pan_is_late or order.pan_is_short
            line.pan_schedule_color = (
                LATE
                if order.pan_is_late
                else DUE
                if order.pan_is_due
                else COLORS.get(line.pan_rental_status, 0)
            )

    @api.depends("product_uom_qty", "pan_qty_out", "pan_rental_stop")
    def _compute_pan_schedule_text(self):
        for line in self:
            line.pan_schedule_quantity = "%s x" % format_quantity(
                self.env, line.product_uom_qty
            )
            line.pan_schedule_return = line.pan_is_overdue and line.pan_rental_stop

    @api.depends(
        "product_id",
        "product_uom_qty",
        "price_subtotal",
        "pan_rental_start",
        "pan_rental_stop",
    )
    def _compute_pan_schedule_price(self):
        """Of the order when there is one, otherwise what a new one will cost without a pricelist."""
        for line in self:
            if line.order_id:
                line.pan_schedule_price = line.currency_id.format(line.price_subtotal)
                continue
            company = line.company_id or self.env.company
            total = line.product_id and line.product_id._pan_get_rental_total(
                line.pan_rental_start,
                line.pan_rental_stop,
                self.env["product.pricelist"],
                company._pan_get_rental_tz(),
                company.currency_id,
                company,
            )
            line.pan_schedule_price = (
                company.currency_id.format(total * line.product_uom_qty)
                if total
                else False
            )

    @api.depends("product_id", "pan_rental_start", "pan_rental_stop")
    def _compute_pan_schedule_free(self):
        for line in self:
            product = line.product_id._origin
            start, stop = line.pan_rental_start, line.pan_rental_stop
            if not product or not start or not stop or stop <= start:
                line.pan_schedule_free = False
                continue
            free = product._pan_get_free(
                start,
                stop,
                line.company_id or self.env.company,
                line._pan_get_schedule_warehouse(),
                order=line.order_id,
            )[product]
            line.pan_schedule_free = (
                False
                if free is None
                else formatLang(
                    self.env, max(free, 0), digits=0 if free % 1 == 0 else 2
                )
            )

    def _pan_get_schedule_warehouse(self):
        """Where a new order would take its goods from."""
        return (
            self.order_id or self.env["sale.order"].new({"pan_is_rental": True})
        )._pan_get_warehouse()

    # ----------------------------------------------------------------------------------------- new and copied

    @api.model_create_multi
    def create(self, vals_list):
        """Drawn on the schedule: the order comes with it."""
        vals_list = [dict(vals) for vals in vals_list]
        for vals in vals_list:
            partner = vals.pop("pan_schedule_partner_id", None)
            if vals.get("order_id") or not partner:
                continue
            if not vals.get("pan_rental_start") or not vals.get("pan_rental_stop"):
                raise UserError(self.env._("Fill in the period."))
            self._pan_check_drawn(vals)
            order = self.env["sale.order"].create(
                {
                    "partner_id": partner,
                    "pan_is_rental": True,
                    "pan_rental_start": vals.pop("pan_rental_start"),
                    "pan_rental_stop": vals.pop("pan_rental_stop"),
                }
            )
            vals["order_id"] = order.id
        return super().create(vals_list)

    def write(self, vals):
        if "pan_gantt_scale" in self.env.context:
            self._pan_check_drawn(vals)
        return super().write(vals)

    def _pan_check_drawn(self, vals):
        """A bar without pieces says nothing. On the order itself 0 is how a line ends."""
        if (vals.get("product_uom_qty", 1) or 0) <= 0:
            raise UserError(self.env._("Fill in how many."))

    def copy(self, default=None):
        """A bar copied to other days is a new order for those days: on the same order it would move the first."""
        default = dict(default or {})
        if "pan_rental_start" not in default or "order_id" in default:
            return super().copy(default)
        period = {
            name: default[name]
            for name in ("pan_rental_start", "pan_rental_stop")
            if name in default
        }
        lines = self.browse()
        for line in self:
            order = line.order_id.copy(period)
            lines |= order.order_line.filtered(
                lambda copied, line=line: copied.product_id == line.product_id
            )[:1]
        return lines

    # ------------------------------------------------------------------------------------------- the timeline

    @api.model
    @api.readonly
    def pan_gantt_load(
        self, domain, field_names, date_start, date_stop, group_by, period, **kwargs
    ):
        """What did not come back is still away: its bar runs on to now."""

        def load(domain, period):
            return super(SaleOrderLine, self).pan_gantt_load(
                domain, field_names, date_start, date_stop, group_by, period, **kwargs
            )

        result = load(domain, period)
        if (date_start, date_stop) != ("pan_rental_start", "pan_rental_stop"):
            return result
        now = fields.Datetime.now()
        begin = fields.Datetime.to_datetime(period["start"])
        if begin < now:
            # What should have been back before this week, and is not.
            earlier = Domain(domain) & Domain(
                [("pan_qty_out", ">", 0), ("pan_rental_stop", "<=", begin)]
            )
            oldest = self.search(earlier, order="pan_rental_stop", limit=1)
            if oldest:
                before = oldest.pan_rental_stop - timedelta(days=1)
                more = load(earlier, {**period, "start": str(before)})
                result["records"] += more["records"]
                result["count"] += more["count"]
                result["info"] = {**more["info"], **result["info"]}
                for name, names in more["names"].items():
                    result["names"][name] = {**names, **result["names"][name]}
        lines = self.browse([record["id"] for record in result["records"]])
        overdue = set(lines.filtered("pan_is_overdue").ids)
        for record in result["records"]:
            if record["id"] in overdue:
                record["pan_rental_stop"] = now
        return result

    def pan_gantt_write(self, vals, seen):
        """A drag changes the whole order, and with the period its prices: what it was goes along to the offer."""
        self.check_access("write")
        lines = self
        if len(self.order_id) == 1 and PERIOD & vals.keys():
            before = Before(self.order_id._pan_get_undo_state())
            lines = self.with_context(pan_rental_before=before)
        return super(SaleOrderLine, lines).pan_gantt_write(vals, seen)

    def _pan_gantt_after(self, vals):
        """What the drag did to the order, with Undo."""
        before = self.env.context.get("pan_rental_before")
        offer = isinstance(before, Before) and self.order_id._pan_offer_undo(before)
        if not offer:
            return super()._pan_gantt_after(vals)
        return {
            "message": offer["message"],
            "button": offer["button"],
            "method": "pan_undo_move",
            "args": [offer["token"]],
        }

    def pan_undo_move(self, token):
        self.order_id._pan_undo_move(token)
        return True

    def _pan_gantt_check_seen(self, seen):
        """The end of a late bar is the moment it was read, not the agreed return."""
        shown = fields.Datetime.to_datetime(seen.get("pan_rental_stop"))
        for line in self:
            is_overdue = shown and line.pan_is_overdue and shown > line.pan_rental_stop
            super(SaleOrderLine, line)._pan_gantt_check_seen(
                {
                    name: value
                    for name, value in seen.items()
                    if not is_overdue or name != "pan_rental_stop"
                }
            )

    @api.model
    def _pan_gantt_rows(self, field_name, domain, start, stop):
        rows = self._pan_get_schedule_rows(field_name)
        if rows is None:
            return super()._pan_gantt_rows(field_name, domain, start, stop)
        asked = {
            condition.field_expr.split(".")[0]
            for condition in Domain(domain).iter_conditions()
        } & {"product_id", "pan_lot_ids"}
        if asked and (rows._name != "product.product" or "pan_lot_ids" in asked):
            return super()._pan_gantt_rows(field_name, domain, start, stop)
        if asked:
            # Who looks for a product wants to see that one, also when nobody rents it.
            rows = rows.filtered_domain(
                Domain(domain).map_conditions(self._pan_to_product_condition)
            )
        return [{"id": row.id, "name": row.display_name} for row in rows]

    @api.model
    def _pan_to_product_condition(self, condition):
        """What a condition on order lines asks of the product itself; the rest does not hide a row."""
        name, _dot, rest = condition.field_expr.partition(".")
        if name != "product_id":
            return Domain.TRUE
        if rest:
            return Domain(rest, condition.operator, condition.value)
        by_name = isinstance(condition.value, str)
        return Domain(
            "display_name" if by_name else "id", condition.operator, condition.value
        )

    @api.model
    def _pan_gantt_row_info(self, field_name, values, start, stop):
        info = super()._pan_gantt_row_info(field_name, values, start, stop)
        values = values.exists()
        notes = self._pan_get_schedule_notes(values)
        free = {}
        if values._name == "product.product":
            # As the bars and the number of pieces: of all shops together.
            free = values._pan_get_free(start, stop, self.env.company)
        for value in values:
            row = info.setdefault(value.id, {})
            if value.id in notes:
                row["note"] = notes[value.id]
                if free.get(value) is not None:
                    row["note"] += self.env._(
                        ", %s free",
                        format_quantity(self.env, max(free[value], 0)),
                    )
            if value._name == "product.product":
                row["image"] = f"/web/image/product.product/{value.id}/image_128"
        return info
