# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.fields import Domain


class Website(models.Model):
    _inherit = "website"

    def _product_domain(self):
        """What is only rented is in the shop too."""
        return Domain(super()._product_domain()) | Domain("pan_rent_ok", "=", True)
