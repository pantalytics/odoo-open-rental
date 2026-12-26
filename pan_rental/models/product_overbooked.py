# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models
from odoo.tools import SQL

from .product_product import LATE_AWAY


class ProductProduct(models.Model):
    """Which products may be promised too often. Fast and a little wide: whether an order is short is said by
    ``sale.order._pan_get_free``, for the orders of these products only."""

    _inherit = "product.product"

    def _pan_get_overbooked(self, company, warehouse=False):
        """Those of these products of which at some moment more is away or promised than there is."""
        pieces = self._pan_get_pieces(company, warehouse)
        counted = self.filtered(lambda product: pieces[product] is not None)
        if not counted:
            return counted
        Line = self.env["sale.order.line"].sudo()
        Line.env.flush_all()
        lines = Line._search(
            self._pan_get_away_domain(company, warehouse)
            & fields.Domain("product_id", "in", counted.ids)
        )
        now = fields.Datetime.now()
        planned = counted._pan_get_planned(company, warehouse)
        more = SQL(
            "".join(
                "UNION ALL SELECT %s, %s::timestamp, 1, %s::float8 " for __ in planned
            ),
            *(value for row in planned for value in row),
        )
        rows = self.env.execute_query(
            SQL(
                """
                WITH uses AS (
                    SELECT line.product_id,
                           line.pan_rental_start - COALESCE(template.pan_preparation_hours, 0) * interval '1 hour'
                               AS start,
                           line.pan_rental_stop AS stop,
                           (line.product_uom_qty - COALESCE(line.pan_qty_out, 0) - COALESCE(line.pan_qty_returned, 0)
                               - COALESCE(line.pan_qty_lost, 0))
                               * line_unit.factor / unit.factor AS waiting,
                           COALESCE(line.pan_qty_out, 0) * line_unit.factor / unit.factor AS away
                      FROM sale_order_line line
                      JOIN product_product product ON product.id = line.product_id
                      JOIN product_template template ON template.id = product.product_tmpl_id
                      JOIN uom_uom unit ON unit.id = template.uom_id
                      JOIN uom_uom line_unit ON line_unit.id = line.product_uom_id
                     WHERE line.id IN %(lines)s
                ), steps (product_id, moment, starts, quantity) AS (
                    SELECT product_id, start, 1, waiting FROM uses WHERE waiting > 0
                    UNION ALL SELECT product_id, stop, 0, -waiting FROM uses WHERE waiting > 0
                    UNION ALL SELECT product_id, LEAST(start, %(now)s), 1, away FROM uses WHERE away > 0
                    UNION ALL SELECT product_id, CASE WHEN stop < %(now)s THEN %(late)s ELSE stop END, 0, -away
                                FROM uses WHERE away > 0
                    %(more)s
                ), totals AS (
                    SELECT product_id, SUM(quantity) OVER (PARTITION BY product_id ORDER BY moment, starts) AS total
                      FROM steps
                )
                SELECT product_id, MAX(total) FROM totals GROUP BY product_id
                """,
                lines=lines.subselect(),
                now=now,
                late=now + LATE_AWAY,
                more=more,
            )
        )
        most = dict(rows)
        return counted.filtered(
            lambda product: most.get(product.id, 0.0) > pieces[product] + 0.001
        )

    def _pan_get_planned(self, company, warehouse=False):
        """What leaves for good, also without a rental: ``[(product id, moment, quantity)]``."""
        return []
