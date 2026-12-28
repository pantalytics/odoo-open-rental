# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    pan_lot_out_ids = fields.Many2many(
        "stock.lot",
        string="Serial Numbers Away",
        compute="_compute_pan_lot_out_ids",
        help="Which pieces the customer has now.",
    )
    pan_lot_ids = fields.Many2many(
        "stock.lot",
        "pan_rental_line_lot_rel",
        "line_id",
        "lot_id",
        string="Serial Numbers",
        copy=False,
        domain="[('product_id', '=', product_id)]",
        help="Which pieces this customer gets. Chosen when the order is confirmed.",
    )
    pan_has_lots = fields.Boolean(compute="_compute_pan_has_lots")

    @api.depends("pan_is_rental", "product_id")
    def _compute_pan_has_lots(self):
        for line in self:
            line.pan_has_lots = (
                line.pan_is_rental
                and line.product_id.is_storable
                and line.product_id.tracking == "serial"
            )

    # -------------------------------------------------------------------------- rented goods are not delivered

    @api.depends("pan_is_rental")
    def _compute_qty_delivered_method(self):
        super()._compute_qty_delivered_method()
        for line in self:
            if line.pan_is_rental:
                line.qty_delivered_method = "pan_rental"

    @api.depends("pan_is_rental")
    def _compute_qty_to_deliver(self):
        super()._compute_qty_to_deliver()
        for line in self:
            if line.pan_is_rental:
                line.display_qty_widget = False

    def _action_launch_stock_rule(self, *, previous_product_uom_qty=False):
        lines = self.filtered(lambda line: not line.pan_is_rental)
        if not lines:
            return True
        return super(SaleOrderLine, lines)._action_launch_stock_rule(
            previous_product_uom_qty=previous_product_uom_qty
        )

    # ------------------------------------------------------------------------------------------------ pieces

    @api.model
    def _pan_get_warehouse_domain(self, warehouse):
        return (
            Domain("order_id.warehouse_id", "=", warehouse.id)
            if warehouse
            else Domain.TRUE
        )

    def _pan_get_lots_out(self):
        """What the customer has, in the unit of the product: ``{lot: quantity}``, an empty lot for goods without."""
        self.ensure_one()
        out = defaultdict(float)
        for handover in self.pan_handover_ids:
            if not handover.undone:
                sign = 1 if handover.kind == "pickup" else -1
                out[handover.lot_id] += sign * handover.quantity
        return {
            lot: quantity
            for lot, quantity in out.items()
            if self.product_id.uom_id.compare(quantity, 0) > 0
        }

    @api.depends("pan_handover_ids.undone", "pan_handover_ids.lot_id", "pan_qty_out")
    def _compute_pan_lot_out_ids(self):
        for line in self:
            line.pan_lot_out_ids = [(6, 0, line._pan_get_lots("return"))]

    @api.model
    def _pan_get_schedule_rows(self, field_name):
        if self._fields[field_name].comodel_name != "stock.lot":
            return super()._pan_get_schedule_rows(field_name)
        return self.env["stock.lot"].search(
            [
                ("product_id.pan_rent_ok", "=", True),
                ("company_id", "in", [*self.env.companies.ids, False]),
            ],
            order="product_id, name",
            limit=1000,
        )

    @api.model
    def _pan_get_schedule_notes(self, rows):
        if rows._name != "stock.lot":
            return super()._pan_get_schedule_notes(rows)
        return {lot.id: lot.product_id.display_name for lot in rows}

    def _pan_get_lots(self, kind):
        self.ensure_one()
        if kind == "return":
            return tuple(lot.id for lot in self._pan_get_lots_out() if lot)
        if self._pan_get_waiting() <= 0:
            return ()
        out = self._pan_get_lots("return")
        return tuple(lot for lot in self.pan_lot_ids._origin.ids if lot not in out)

    def _pan_get_lots_back(self):
        """What this customer had and brought back."""
        self.ensure_one()
        had = self.pan_handover_ids.filtered(lambda handover: not handover.undone)
        return had.lot_id - had.lot_id.browse(self._pan_get_lots("return"))

    def write(self, vals):
        if "pan_lot_ids" not in vals:
            return super().write(vals)
        before = {line: line.pan_lot_ids for line in self}
        result = super().write(vals)
        for line in self.filtered(
            lambda line: line.pan_is_rental and line.state == "sale"
        ):
            chosen = line.pan_lot_ids - before[line]
            if chosen or line.pan_lot_ids != before[line]:
                self.env["pan.rental.guard"].sudo()._take(line.product_id)
                line.order_id._pan_choose_pieces({line: chosen})
        self.order_id._pan_drop_hold()
        return result

    def _pan_get_undo_values(self):
        return {**super()._pan_get_undo_values(), "lots": sorted(self.pan_lot_ids.ids)}

    def _pan_put_back(self, values):
        """The same pieces, when they are still free."""
        super()._pan_put_back(values)
        lots = self.env["stock.lot"].browse(values.get("lots", ()))
        if self.sudo().pan_lot_ids != lots:
            self.sudo().pan_lot_ids = lots

    def _pan_set_lots(self, lots):
        """Without looking whether they are free: that is known."""
        for line in self:
            if line.pan_lot_ids != lots:
                super(SaleOrderLine, line.sudo()).write(
                    {"pan_lot_ids": [(6, 0, lots.ids)]}
                )

    def _pan_get_document_details(self):
        details = super()._pan_get_document_details()
        lots = (
            self.pan_lot_ids
            | self.pan_handover_ids.filtered(
                lambda handover: not handover.undone
            ).lot_id
        )
        return details + [lot.name for lot in lots]

    def _pan_get_stop_details(self, kind):
        lots = self.env["stock.lot"].browse(self._pan_get_lots(kind))
        return super()._pan_get_stop_details(kind) + lots.mapped("name")

    def _pan_check_lot(self, lot):
        self.ensure_one()
        if not lot:
            raise UserError(
                self.env._("Which serial number of %s?", self.product_id.display_name)
            )
        if lot.product_id != self.product_id:
            raise UserError(
                self.env._(
                    "%(lot)s is not a %(product)s.",
                    lot=lot.name,
                    product=self.product_id.display_name,
                )
            )
