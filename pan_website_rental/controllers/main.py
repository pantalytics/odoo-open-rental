# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.website_sale.controllers.main import WebsiteSale
from odoo.http import request, route
from odoo.tools import format_amount


def read_number(value, default=0):
    """A whole number of what a browser sent."""
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def read_quantity(value):
    """What is no number is 1. It can be less than that."""
    return min(read_number(value, 1), 1000000)


def read_product(value):
    """What somebody asks about, empty when there is no such product."""
    number = read_number(value)
    # The database has no higher ones, and refuses to look for them.
    known = [number] if 0 < number < 2**31 else []
    return request.env["product.product"].search([("id", "in", known)])


class WebsiteRental(WebsiteSale):
    # ----------------------------------------------------------------------------------- the days in the shop

    def _pan_get_shop_days(self, post):
        """The days a visitor wants to rent, read by the server, or None. ``start`` is empty when nobody can."""
        first, last = post.get("rental_from"), post.get("rental_to")
        website = request.website
        if not (first and last) or not website.is_view_active(
            "pan_website_rental.filter_rental_date"
        ):
            return None
        return website.company_id._pan_read_web_days(first, last, request.cart)

    def _pan_get_day_params(self, post):
        days = self._pan_get_shop_days(post)
        return {"rental_from": days["first"], "rental_to": days["last"]} if days else {}

    def _shop_get_query_url_kwargs(self, *args, **kwargs):
        return {
            **super()._shop_get_query_url_kwargs(*args, **kwargs),
            **self._pan_get_day_params(kwargs),
        }

    def _get_product_query_params(self, **kwargs):
        return {
            **super()._get_product_query_params(**kwargs),
            **self._pan_get_day_params(kwargs),
        }

    def _shop_lookup_products(self, options, post, search, website):
        term, count, products = super()._shop_lookup_products(
            options, post, search, website
        )
        days = self._pan_get_shop_days(post)
        if days and not days["problem"]:
            free = products._pan_get_web_totals(
                days["first"], days["last"], request.cart
            )
            products = products.filtered(lambda product: product in free)
            count = len(products)
        return term, count, products

    def _get_additional_shop_values(self, values, **kwargs):
        result = super()._get_additional_shop_values(values, **kwargs)
        website = request.website
        if website.is_view_active("pan_website_rental.filter_rental_date"):
            result["pan_rentals"] = website._pan_has_rentals()
        days = self._pan_get_shop_days(kwargs)
        if not days:
            return result
        result["pan_days"] = days
        if not days["problem"]:
            totals = values["products"]._pan_get_web_totals_shown(
                days["first"], days["last"], request.cart
            )
            get_prices = values["get_product_prices"]
            result["get_product_prices"] = lambda product: {
                **get_prices(product),
                **totals.get(product.id, {}),
            }
        return result

    def _prepare_product_values(self, product, category, **kwargs):
        values = super()._prepare_product_values(product, category, **kwargs)
        if product.pan_rent_ok:
            values["pan_period"] = product._pan_get_web_start(
                kwargs.get("rental_from"),
                kwargs.get("rental_to"),
                values["product_variant"],
            )
        return values

    # --------------------------------------------------------------------------------- the page of a product

    @route(
        "/shop/rent/days",
        type="jsonrpc",
        auth="public",
        methods=["POST"],
        website=True,
        sitemap=False,
        readonly=True,
    )
    def pan_rent_days(self, product_id=None, quantity=1):
        """The days on which a product, or without one something in the cart, is not free. Nothing else is said."""
        cart = request.cart
        if product_id is None:
            days = cart._pan_get_web_taken_days() if cart else set()
        else:
            product = read_product(product_id)
            if not product.pan_rent_ok or not product._is_add_to_cart_allowed():
                return []
            in_cart = cart._pan_get_needs().get(product, 0.0) if cart else 0.0
            days = product._pan_get_web_taken_days(
                max(read_quantity(quantity), 1) + in_cart, cart
            )
        return sorted(map(str, days))

    @route(
        "/shop/rent/offer",
        type="jsonrpc",
        auth="public",
        methods=["POST"],
        website=True,
        sitemap=False,
        readonly=True,
    )
    def pan_rent_offer(
        self, product_id=None, start=None, stop=None, quantity=1, by_days=False
    ):
        """The price of a period and whether it is free.

        :param by_days: the visitor chose days and no hours; the answer has the period with the hours that go with them
        """
        product, quantity = read_product(product_id), read_quantity(quantity)
        if not product:
            return {"problem": request.env._("This is not for rent."), "total": ""}
        period = {}
        if by_days and product.pan_rent_ok and product._is_add_to_cart_allowed():
            days = product._pan_get_web_offers(start, stop, request.cart, quantity)
            if days:
                found = days[product]
                period = request.website.company_id._pan_format_web_period(
                    found["start"], found["stop"]
                )
                start, stop = period["start"], period["stop"]
        offer = product._pan_get_web_offer(start, stop, quantity, request.cart)
        total = offer["total"]
        return {
            **period,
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
    def pan_rent_period(self, start=None, stop=None):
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
