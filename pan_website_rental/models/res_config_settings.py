# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    pan_rental_min_duration = fields.Float(
        related="company_id.pan_rental_min_duration", readonly=False
    )
    pan_rental_min_unit = fields.Selection(
        related="company_id.pan_rental_min_unit", readonly=False
    )
    pan_closed_mon = fields.Boolean(related="company_id.pan_closed_mon", readonly=False)
    pan_closed_tue = fields.Boolean(related="company_id.pan_closed_tue", readonly=False)
    pan_closed_wed = fields.Boolean(related="company_id.pan_closed_wed", readonly=False)
    pan_closed_thu = fields.Boolean(related="company_id.pan_closed_thu", readonly=False)
    pan_closed_fri = fields.Boolean(related="company_id.pan_closed_fri", readonly=False)
    pan_closed_sat = fields.Boolean(related="company_id.pan_closed_sat", readonly=False)
    pan_closed_sun = fields.Boolean(related="company_id.pan_closed_sun", readonly=False)
