# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields, models
from odoo.addons.base.models.res_partner import _tz_get


class ResCompany(models.Model):
    _inherit = "res.company"

    pan_rental_tz = fields.Selection(
        _tz_get,
        string="Rental Time Zone",
        default=lambda self: self.env.user.tz,
        help="The clock days, nights and closed days go by.",
    )
    pan_preparation_hours = fields.Float(
        string="Default Preparation Time",
        help="Hours between a return and the next pick-up. For new products.",
    )
    pan_late_price_hour = fields.Monetary(string="Default Late Price per Hour")
    pan_late_price_day = fields.Monetary(string="Default Late Price per Day")
    pan_late_margin_hours = fields.Float(
        string="Late Margin",
        default=1.0,
        help="Hours somebody may be late for nothing.",
    )
    pan_rental_cost_product_id = fields.Many2one(
        "product.product",
        string="Product for Rental Costs",
        ondelete="restrict",
        help="On the order for late returns, and for a longer rental after the invoice.",
    )

    def _pan_get_rental_tz(self):
        self.ensure_one()
        company = self.sudo()
        return (
            company.pan_rental_tz
            # Without the working hours app there is no calendar.
            or ("resource_calendar_id" in self and company.resource_calendar_id.tz)
            or company.partner_id.tz
            or self.env.ref("base.user_admin").sudo().tz
            or "UTC"
        )

    def _pan_get_late_margin(self):
        """How long after its moment a pick-up or return is not late yet."""
        return timedelta(hours=max(self.sudo().pan_late_margin_hours, 0.0))

    def _pan_get_cost_product(self):
        """The service product of our cost lines, made the first time it is needed."""
        self.ensure_one()
        company = self.sudo()
        if not company.pan_rental_cost_product_id:
            company.pan_rental_cost_product_id = (
                self.env["product.product"]
                .sudo()
                .with_company(self)
                .create(
                    {
                        "name": self.env._("Rental Costs"),
                        "type": "service",
                        "invoice_policy": "order",
                        "list_price": 0.0,
                        "purchase_ok": False,
                        "company_id": self.id,
                    }
                )
            )
        return company.pan_rental_cost_product_id.with_env(self.env)
