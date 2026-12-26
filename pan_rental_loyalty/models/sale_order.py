# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _get_no_effect_on_threshold_lines(self):
        """A deposit is not spent: it earns nothing, and nothing goes off it."""
        return super()._get_no_effect_on_threshold_lines() | self.order_line.filtered(
            lambda line: line.pan_cost_kind in ("deposit", "deposit_back")
        )
