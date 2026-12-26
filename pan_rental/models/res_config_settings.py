# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    pan_rental_tz = fields.Selection(related="company_id.pan_rental_tz", readonly=False)
    pan_preparation_hours = fields.Float(
        related="company_id.pan_preparation_hours", readonly=False
    )
    pan_late_price_hour = fields.Monetary(
        related="company_id.pan_late_price_hour",
        readonly=False,
        currency_field="currency_id",
    )
    pan_late_price_day = fields.Monetary(
        related="company_id.pan_late_price_day",
        readonly=False,
        currency_field="currency_id",
    )
    pan_late_margin_hours = fields.Float(
        related="company_id.pan_late_margin_hours", readonly=False
    )
    pan_rental_cost_product_id = fields.Many2one(
        related="company_id.pan_rental_cost_product_id", readonly=False
    )
    pan_deposit_account_id = fields.Many2one(
        related="company_id.pan_deposit_account_id", readonly=False
    )
