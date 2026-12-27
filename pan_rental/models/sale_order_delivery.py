# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.tools import format_date, format_time

from ..tools import format_quantity, to_wall


class SaleOrder(models.Model):
    """The paper for who drives: what to bring where, and what to collect."""

    _inherit = "sale.order"

    def _pan_get_stops(self):
        """What is still to bring and to collect for these orders, by day and by time on the clock of the company:
        ``[(day, [{time, kind, order, rows}])]``, a row is ``(product, quantity, unit, details)``."""
        stops = []
        for order in self.filtered("pan_is_rental"):
            tz = order.company_id._pan_get_rental_tz()
            for kind, is_open, moment in (
                ("pickup", order.pan_can_pickup, order.pan_rental_start),
                ("return", order.pan_can_return, order.pan_rental_stop),
            ):
                rows = order._pan_get_stop_rows(kind) if is_open else []
                if rows:
                    stop = {"kind": kind, "order": order, "rows": rows}
                    stop["time"] = format_time(
                        self.env, moment, tz=tz, time_format="short"
                    )
                    stops.append((to_wall(moment, tz), stop))
        days = {}
        for wall, stop in sorted(stops, key=lambda row: (row[0], row[1]["order"].id)):
            day = format_date(self.env, wall.date(), date_format="EEEE d MMMM y")
            days.setdefault(day, []).append(stop)
        return list(days.items())

    def _pan_get_stop_rows(self, kind):
        self.ensure_one()
        rows = [
            (
                line.product_id.display_name,
                format_quantity(self.env, line._pan_get_open(kind)),
                line.product_id.uom_id,
                line._pan_get_stop_details(kind),
            )
            for line in self._pan_get_rental_lines()
            if line._pan_get_open(kind) > 0
        ]
        if kind == "pickup":
            # What is sold with it goes along.
            rows += [
                (
                    line.product_id.display_name,
                    format_quantity(
                        self.env, line.product_uom_qty - line.qty_delivered
                    ),
                    line.product_uom_id,
                    [],
                )
                for line in self.order_line
                if not line.display_type
                and not line.pan_is_rental
                and not line.pan_cost_of_id
                and line.product_id.type == "consu"
                and line.product_uom_id.compare(
                    line.product_uom_qty, line.qty_delivered
                )
                > 0
            ]
        return rows


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _pan_get_stop_details(self, kind):
        """Which pieces, in words."""
        self.ensure_one()
        return []
