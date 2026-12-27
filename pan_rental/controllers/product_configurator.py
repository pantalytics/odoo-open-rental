# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.sale.controllers.product_configurator import (
    SaleProductConfiguratorController,
)


class ProductConfigurator(SaleProductConfiguratorController):
    def _get_basic_product_information(
        self, product_or_template, pricelist, combination, **kwargs
    ):
        values = super()._get_basic_product_information(
            product_or_template, pricelist, combination, **kwargs
        )
        if kwargs.get("pan_rental_start") and product_or_template.pan_rent_ok:
            # The extra price of a variant is for who buys it.
            values["show_extra_price"] = False
        return values
