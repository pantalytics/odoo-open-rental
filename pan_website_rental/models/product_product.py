# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.http import request


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _website_show_quick_add(self):
        return (
            not self.product_tmpl_id._pan_is_only_rented()
            and super()._website_show_quick_add()
        )

    def _is_add_to_cart_allowed(self):
        if not self.product_tmpl_id._pan_is_only_rented():
            return super()._is_add_to_cart_allowed()
        # Its sales price does not matter.
        return self.env.user.has_group("base.group_system") or bool(
            self.active
            and self.website_published
            and request.website.has_ecommerce_access()
        )

    def _pan_get_web_offer(self, start, stop, quantity, order):
        """What a visitor gets for a period, in words of the shop: ``{problem, total, free}``.

        :param start: what the browser sent, never trusted
        :param order: the cart, may be empty
        """
        self.ensure_one()
        website = request.website
        company = website.company_id
        offer = {"problem": "", "total": None, "free": None}
        if not self.pan_rent_ok or not self._is_add_to_cart_allowed():
            offer["problem"] = self.env._("This is not for rent.")
            return offer
        start, stop, offer["problem"] = company._pan_read_web_period(start, stop)
        if offer["problem"]:
            return offer
        total = self._pan_get_rental_total(
            start,
            stop,
            request.pricelist,
            company._pan_get_rental_tz(),
            website.currency_id,
            company,
        )
        if total is None:
            offer["problem"] = self.env._("This is not for rent in this period.")
            return offer
        offer["total"] = quantity * website.currency_id.round(
            self.product_tmpl_id._pan_get_web_price(total, website, self)
        )
        offer["free"] = self._pan_get_web_free(start, stop, order)
        offer["problem"] = order._pan_check_same_period(start, stop) or (
            order._pan_explain_free(self, quantity, offer["free"])
        )
        return offer

    def _pan_get_web_free(self, start, stop, order):
        """How many can still go in the cart. None: not counted."""
        self.ensure_one()
        website = request.website
        asking = order or self.env["sale.order"].sudo().new(
            {"company_id": website.company_id.id, "website_id": website.id}
        )
        free = self.sudo()._pan_get_free(
            start, stop, website.company_id, asking._pan_get_warehouse(), order
        )[self.sudo()]
        if free is None:
            return None
        in_cart = order._pan_get_needs().get(self, 0.0) if order else 0.0
        return max(free - in_cart, 0.0)

    def _to_markup_data(self, website):
        """Search engines get the price of the shortest period instead of a sales price of 0."""
        data = super()._to_markup_data(website)
        template = self.product_tmpl_id
        if template._pan_is_only_rented() and "offers" in data:
            prices = template._get_sales_prices(website)[template.id]
            data["offers"]["price"] = prices.get("pan_rental_price", 0.0)
        return data
