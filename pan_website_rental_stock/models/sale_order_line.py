# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _check_availability(self):
        return self.pan_is_rental or super()._check_availability()

    def _get_max_available_qty(self):
        return None if self.pan_is_rental else super()._get_max_available_qty()
