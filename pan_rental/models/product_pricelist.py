# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class ProductPricelist(models.Model):
    _inherit = "product.pricelist"

    pan_rental_price_ids = fields.One2many(
        "pan.rental.price", "pricelist_id", string="Rental Prices", copy=True
    )
