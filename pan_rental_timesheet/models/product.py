# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.onchange("type", "service_type", "service_policy")
    def _onchange_service_fields(self):
        """Timesheets makes the unit Hours here, also after Rental was ticked."""
        super()._onchange_service_fields()
        self._onchange_unit_of_rental()


class ProductProduct(models.Model):
    _inherit = "product.product"

    @api.onchange("type", "service_type", "service_policy")
    def _onchange_service_fields(self):
        super()._onchange_service_fields()
        self._onchange_unit_of_rental()
