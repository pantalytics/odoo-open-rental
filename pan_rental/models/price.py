# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class RentalPrice(models.Model):
    _name = "pan.rental.price"
    _description = "Rental Price"
    _order = "product_tmpl_id, pricelist_id, period_id, id"
    _rec_name = "period_id"

    product_tmpl_id = fields.Many2one(
        "product.template",
        string="Product",
        required=True,
        index=True,
        ondelete="cascade",
    )
    product_ids = fields.Many2many(
        "product.product",
        "pan_rental_price_product_rel",
        "price_id",
        "product_id",
        string="Variants",
        domain="[('product_tmpl_id', '=', product_tmpl_id)]",
        help="Only for these variants. Goes before a price for all variants.",
    )
    pricelist_id = fields.Many2one(
        "product.pricelist",
        index="btree_not_null",
        ondelete="cascade",
        help="Only for this pricelist. Goes before a price without one.",
    )
    period_id = fields.Many2one("pan.rental.period", required=True, ondelete="restrict")
    price = fields.Monetary(required=True)
    currency_id = fields.Many2one(
        "res.currency", compute="_compute_currency_id", store=True, precompute=True
    )

    _check_price = models.Constraint("CHECK(price >= 0)", "A price is 0 or more.")

    @api.depends("pricelist_id.currency_id", "product_tmpl_id.currency_id")
    def _compute_currency_id(self):
        for price in self:
            price.currency_id = (
                price.pricelist_id.currency_id
                or price.product_tmpl_id.currency_id
                or self.env.company.currency_id
            )

    @api.depends("period_id", "price", "currency_id")
    def _compute_display_name(self):
        for price in self:
            amount = price.currency_id.format(price.price) if price.currency_id else ""
            price.display_name = f"{amount} / {price.period_id.name or ''}"
