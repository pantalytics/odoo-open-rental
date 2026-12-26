# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    pan_rental_location_id = fields.Many2one(
        "stock.location",
        string="Location of Rented Goods",
        domain="[('usage', '=', 'internal'), ('company_id', '=', id)]",
        check_company=True,
    )

    def _pan_get_rental_location(self):
        """Where rented goods are. The company's own, outside every warehouse: still its goods, not on the shelf."""
        self.ensure_one()
        company = self.sudo()
        if not company.pan_rental_location_id:
            company.pan_rental_location_id = (
                self.env["stock.location"]
                .sudo()
                .create(
                    {
                        "name": self.env._("At Customers"),
                        "usage": "internal",
                        "company_id": self.id,
                    }
                )
            )
        return company.pan_rental_location_id


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    pan_rental_location_id = fields.Many2one(
        related="company_id.pan_rental_location_id", readonly=False
    )
