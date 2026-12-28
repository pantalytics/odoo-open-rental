# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.fields import Domain


class Website(models.Model):
    _inherit = "website"

    def _product_domain(self):
        """What is only rented is in the shop too."""
        return Domain(super()._product_domain()) | Domain("pan_rent_ok", "=", True)

    def _pan_has_rentals(self):
        """Whether a visitor finds something for rent in this shop."""
        domain = Domain(self.sale_product_domain()) & Domain("pan_rent_ok", "=", True)
        return bool(self.env["product.template"].search_count(domain, limit=1))

    def _get_basic_feed_product_domain(self):
        """A list of goods for sale, for other websites, has no place for a price per day."""
        return super()._get_basic_feed_product_domain() & Domain("sale_ok", "=", True)
