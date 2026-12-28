# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models

from ..models.sale_order_deposit import DEPOSIT


class SaleOrderDiscount(models.TransientModel):
    _inherit = "sale.order.discount"

    def _get_discountable_order_lines(self):
        """A deposit goes back whole, so there is nothing to give a discount on."""
        lines = super()._get_discountable_order_lines()
        return lines.filtered(lambda line: line.pan_cost_kind not in DEPOSIT)
