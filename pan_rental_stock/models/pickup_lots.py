# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime

from odoo import api, fields, models
from odoo.fields import Domain


class SaleOrderLine(models.Model):
    """Which pieces to give at the counter."""

    _inherit = "sale.order.line"

    def _pan_get_pickup_lots(self):
        """The pieces of this line that are on the shelf and free from now until the return, best first."""
        self.ensure_one()
        order, product = self.order_id, self.product_id
        if not self.pan_has_lots or not order.pan_rental_stop:
            return self.env["stock.lot"]
        now = fields.Datetime.now()
        pieces, away = order._pan_get_lot_uses(product)[product]
        free = product._pan_get_free_lots(
            pieces,
            away,
            min(order.pan_rental_start, now),
            max(order.pan_rental_stop, now),
            order,
        )
        shelf = (
            self.env["stock.quant"]
            .sudo()
            ._read_group(
                [
                    ("product_id", "=", product.id),
                    ("lot_id", "!=", False),
                    ("location_id", "child_of", order.warehouse_id.lot_stock_id.id),
                    ("quantity", ">", 0),
                ],
                aggregates=["lot_id:recordset"],
            )[0][0]
        )
        return self._pan_sort_pickup_lots(
            self.env["stock.lot"].browse(lot.id for lot in shelf if lot.id in free)
        )

    def _pan_sort_pickup_lots(self, lots):
        """What is chosen for this line, then what is back the longest, and last what another line of the order gets."""
        self.ensure_one()
        own = self.pan_lot_ids
        others = (self.order_id._pan_get_rental_lines() - self).pan_lot_ids
        back = dict(
            self.env["pan.rental.handover"]
            .sudo()
            ._read_group(
                [
                    ("lot_id", "in", lots.ids),
                    ("kind", "=", "return"),
                    ("undone", "=", False),
                ],
                ["lot_id"],
                ["date:max"],
            )
        )
        return lots.sorted(
            lambda lot: (
                lot not in own,
                lot in others,
                back.get(lot.sudo(), datetime.min),
                lot.name,
            )
        )


class StockLot(models.Model):
    _inherit = "stock.lot"

    pan_pickup_line_id = fields.Many2one(
        "sale.order.line",
        string="Can Be Picked Up For",
        compute="_compute_pan_pickup_line_id",
        search="_search_pan_pickup_line_id",
    )

    def _compute_pan_pickup_line_id(self):
        self.pan_pickup_line_id = False

    @api.model
    def _search_pan_pickup_line_id(self, operator, value):
        """The pieces a line can get now."""
        if operator != "in":
            return NotImplemented
        lines = self.env["sale.order.line"].browse(filter(None, value)).exists()
        lines.check_access("read")
        found = self.browse().union(*(line._pan_get_pickup_lots() for line in lines))
        return Domain("id", "in", found.ids)

    @api.model
    def name_search(self, name="", domain=None, operator="ilike", limit=100):
        """At the counter the best piece is on top."""
        line = self.env["sale.order.line"].browse(
            self.env.context.get("pan_pickup_line_id")
        )
        if not line.exists():
            return super().name_search(name, domain, operator, limit)
        line.check_access("read")
        named = Domain("display_name", operator, name) if name else Domain.TRUE
        lots = self.search(Domain(domain or Domain.TRUE) & named)
        lots = line._pan_sort_pickup_lots(lots)[:limit]
        return [(lot.id, lot.name) for lot in lots]
