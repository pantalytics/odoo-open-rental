# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime

from odoo import fields, models
from odoo.addons.pan_rental.models.product_product import LATE_AWAY
from odoo.tools import SQL


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _pan_get_planned(self, company, warehouse=False):
        return [
            (move.product_id.id, move.date, move.product_qty)
            for move in self.filtered("is_storable")._pan_get_deliveries(
                datetime.max, company, warehouse
            )
        ]

    def _pan_get_overbooked(self, company, warehouse=False):
        """Also goods with a serial number of which somebody has none, or the same one as somebody else: there may be
        pieces enough, and not one that is free all the time."""
        stored = self.filtered("is_storable")
        # What Inventory does not follow is there for the whole company, whatever the warehouse of the order.
        result = super(ProductProduct, self - stored)._pan_get_overbooked(company)
        result |= super(ProductProduct, stored)._pan_get_overbooked(company, warehouse)
        serials = (stored - result).filtered(
            lambda product: product.tracking == "serial"
        )
        if not serials:
            return result
        planned = serials._pan_get_deliveries(datetime.max, company, warehouse)
        result |= planned.product_id.with_env(self.env)
        serials -= result
        if not serials:
            return result
        now = fields.Datetime.now()
        lines = (
            self.env["sale.order.line"]
            .sudo()
            ._search(
                self._pan_get_away_domain(company, warehouse)
                & fields.Domain("product_id", "in", serials.ids)
            )
        )
        rows = self.env.execute_query(
            SQL(
                """
                WITH uses AS (
                    SELECT line.id, line.order_id, line.product_id,
                           LEAST(line.pan_rental_start, CASE WHEN line.pan_qty_out > 0 THEN %(now)s END)
                               - COALESCE(template.pan_preparation_hours, 0) * interval '1 hour' AS start,
                           CASE WHEN line.pan_qty_out > 0 AND line.pan_rental_stop < %(now)s
                                THEN %(late)s ELSE line.pan_rental_stop END AS stop,
                           line.product_uom_qty * line_unit.factor / unit.factor AS quantity
                      FROM sale_order_line line
                      JOIN product_product product ON product.id = line.product_id
                      JOIN product_template template ON template.id = product.product_tmpl_id
                      JOIN uom_uom unit ON unit.id = template.uom_id
                      JOIN uom_uom line_unit ON line_unit.id = line.product_uom_id
                     WHERE line.id IN %(lines)s
                       AND line.product_uom_qty > COALESCE(line.pan_qty_returned, 0) + COALESCE(line.pan_qty_lost, 0)
                ), lots AS (
                    SELECT uses.*, rel.lot_id
                      FROM uses JOIN pan_rental_line_lot_rel rel ON rel.line_id = uses.id
                )
                SELECT product_id
                  FROM uses LEFT JOIN pan_rental_line_lot_rel rel ON rel.line_id = uses.id
              GROUP BY uses.id, product_id, quantity
                HAVING COUNT(rel.lot_id) < ROUND(quantity::numeric)
                UNION
                SELECT one.product_id
                  FROM lots one JOIN lots other
                    ON other.lot_id = one.lot_id AND other.order_id != one.order_id
                       AND other.start < one.stop AND other.stop > one.start
                """,
                now=now,
                late=now + LATE_AWAY,
                lines=lines.subselect(),
            )
        )
        found = {product_id for (product_id,) in rows}
        pieces = serials._pan_get_pieces(company, warehouse)
        chosen = self.env.execute_query(
            SQL(
                """
                SELECT DISTINCT line.product_id, rel.lot_id
                  FROM sale_order_line line JOIN pan_rental_line_lot_rel rel ON rel.line_id = line.id
                 WHERE line.id IN %s
                """,
                lines.subselect(),
            )
        )
        there = {product.id: pieces[product].lots for product in serials}
        # Chosen, and no longer in the warehouse.
        found |= {
            product_id
            for product_id, lot_id in chosen
            if lot_id not in there[product_id]
        }
        return result | serials.filtered(lambda product: product.id in found)
