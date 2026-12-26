# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.website_sale.controllers.main import WebsiteSale
from odoo.http import request, route
from odoo.tools import format_amount


class WebsiteRental(WebsiteSale):
    @route(
        "/shop/rent/offer",
        type="jsonrpc",
        auth="public",
        methods=["POST"],
        website=True,
        sitemap=False,
        readonly=True,
    )
    def pan_rent_offer(self, product_id, start, stop, quantity=1):
        """The price of a period and whether it is free."""
        product = request.env["product.product"].search([("id", "=", int(product_id))])
        quantity = min(max(int(quantity or 1), 1), 1000000)
        if not product:
            return {"problem": request.env._("This is not for rent."), "total": ""}
        offer = product._pan_get_web_offer(start, stop, quantity, request.cart)
        total = offer["total"]
        return {
            "problem": offer["problem"],
            "total": ""
            if total is None
            else format_amount(request.env, total, request.website.currency_id),
        }

    @route(
        "/shop/rent/period",
        type="jsonrpc",
        auth="public",
        methods=["POST"],
        website=True,
        sitemap=False,
    )
    def pan_rent_period(self, start, stop):
        """Another period for the cart. The answer is what is wrong with it, or nothing."""
        cart = request.cart
        if not cart or cart.state != "draft" or not cart._pan_get_rental_lines():
            return {"problem": request.env._("Your cart changed. Refresh the page.")}
        return {"problem": cart._pan_move_web_period(start, stop)}

    def _check_cart(self, order_sudo):
        redirection = super()._check_cart(order_sudo)
        if not redirection and order_sudo._pan_get_cart_problem():
            # The cart says what it is.
            return request.redirect("/shop/cart")
        return redirection
