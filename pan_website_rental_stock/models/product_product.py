# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _is_sold_out(self):
        """All away today says nothing about next month."""
        return not self.product_tmpl_id._pan_is_only_rented() and super()._is_sold_out()
