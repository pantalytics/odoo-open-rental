# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models

ENOUGH = 1e9


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _get_cart_and_free_qty(self, product):
        """Whether a rental fits is counted per period, by pan_website_rental."""
        if self.env.context.get("pan_web_rental") and product.pan_rent_ok:
            return 0.0, ENOUGH
        return super()._get_cart_and_free_qty(product)

    def _get_common_product_lines(self, product_id=None):
        return (
            super()
            ._get_common_product_lines(product_id)
            .filtered(lambda line: not line.pan_is_rental)
        )
