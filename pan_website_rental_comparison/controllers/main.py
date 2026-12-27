# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.website_sale_comparison.controllers.main import (
    WebsiteSaleProductComparison,
)
from odoo.http import request, route


class RentalProductComparison(WebsiteSaleProductComparison):
    @route()
    def get_product_data(self, product_ids):
        result = super().get_product_data(product_ids)
        products = request.env["product.product"].browse([row["id"] for row in result])
        for product, row in zip(products, result):
            if product.product_tmpl_id._pan_is_only_rented():
                info = product._get_combination_info_variant()
                row["pan_rental_period"] = info["pan_rental_period"]
        return result
