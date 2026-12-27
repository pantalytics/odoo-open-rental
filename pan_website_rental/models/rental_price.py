# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class RentalPrice(models.Model):
    _inherit = "pan.rental.price"

    def _pan_get_web_period(self):
        """What it costs that much per, empty for a price that is the same however long somebody rents."""
        return self.period_id.duration and self.period_id.name or ""
