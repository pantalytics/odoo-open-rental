# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class StockMove(models.Model):
    _inherit = "stock.move"

    pan_handover_id = fields.Many2one(
        "pan.rental.handover",
        string="Pick-up or Return",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="set null",
    )

    def _action_done(self, cancel_backorder=False):
        """Goods for rent that arrive in another shop, with an internal transfer for example."""
        arriving = self.filtered(
            lambda move: (
                move.product_id.pan_rent_ok
                and move.location_dest_id.warehouse_id
                and move.location_dest_id.warehouse_id != move.location_id.warehouse_id
                and len(move.company_id._pan_get_warehouses()) > 1
            )
        )
        # A pick-up or return does this itself.
        self.env["pan.rental.guard"].sudo()._take(
            arriving.filtered(lambda move: not move.pan_handover_id).product_id
        )
        done = super()._action_done(cancel_backorder=cancel_backorder)
        lines = (arriving & done).move_line_ids.filtered(
            lambda line: line.lot_id and line.product_id.tracking == "serial"
        )
        for warehouse, rows in lines.grouped(
            lambda line: line.location_dest_id.warehouse_id
        ).items():
            self.env["sale.order.line"]._pan_let_go(
                rows.lot_id, warehouse.company_id, warehouse
            )
        return done
