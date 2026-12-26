# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import contextmanager

from odoo import models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @contextmanager
    def _pan_keep_rented(self):
        """What is rented stays rented and what is bought stays bought, whatever the order becomes."""
        rented = self.filtered("pan_is_rental")
        yield
        for lines, value in ((rented, True), (self - rented, False)):
            changed = lines.filtered(lambda line: line.pan_is_rental != value)
            if changed:
                changed.pan_is_rental = value

    def write(self, vals):
        """An old cart merged into the one of now: the rentals in it follow the period of the cart they come in."""
        target = self.env["sale.order"].browse(vals.get("order_id"))
        rented = self.filtered("pan_is_rental")
        if not target or not target.website_id or target.state != "draft":
            return super().write(vals)
        source = rented.order_id - target
        if len(source) == 1 and not target._pan_get_rental_lines():
            target._pan_set_web_period(source.pan_rental_start, source.pan_rental_stop)
        with self._pan_keep_rented():
            result = super().write(vals)
        rented._pan_refresh_price()
        return result

    def _show_in_cart(self):
        """The deposit is with the totals: a visitor chooses what to rent, and not how much deposit."""
        return self.pan_cost_kind != "deposit" and super()._show_in_cart()

    def _is_reorder_allowed(self):
        """Ordering a rental again needs a new period."""
        return not self.pan_is_rental and super()._is_reorder_allowed()
