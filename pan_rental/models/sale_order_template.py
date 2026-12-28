# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models
from odoo.fields import Domain


class SaleOrderTemplateLine(models.Model):
    _inherit = "sale.order.template.line"

    @api.model
    def _product_id_domain(self):
        """Also what is only rented out."""
        return list(
            Domain(super()._product_id_domain())
            | Domain([("pan_rent_ok", "=", True), ("type", "!=", "combo")])
        )
