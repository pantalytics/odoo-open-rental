# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields, models
from odoo.addons.pan_rental.tools import full_days
from odoo.http import request

from .res_company import FAR

# The codes of UN/CEFACT, which search engines read.
UNIT_CODES = {"hour": "HUR", "day": "DAY", "week": "WEE", "month": "MON", "year": "ANN"}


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
        free = self._pan_get_web_free_all(start, stop, order)[self]
        if free is None:
            return None
        in_cart = order._pan_get_needs().get(self, 0.0) if order else 0.0
        return max(free - in_cart, 0.0)

    def _pan_get_web_free_all(self, start, stop, order):
        """How many are free in the shop, per product, without what the cart itself holds. None: not counted."""
        company = request.website.company_id
        products = self.sudo()
        free = products._pan_get_free(
            start, stop, company, order._pan_get_web_warehouse(), order
        )
        return {product: free[product.sudo()] for product in self}

    def _pan_get_web_taken_days(self, quantity, order):
        """The days no moment of which has ``quantity`` pieces free. Days only: how many, and for whom, is not said."""
        self.ensure_one()
        company = request.website.company_id
        warehouse = order._pan_get_web_warehouse()
        product = self.sudo()
        pieces = product._pan_get_pieces(company, warehouse)[product]
        if pieces is None or pieces < quantity:
            # More than there are: the words beside the button say so.
            return set()
        now = fields.Datetime.now()
        # Ready again before the next one starts.
        rest = timedelta(hours=product.pan_preparation_hours)
        away = product._pan_get_away(now - rest, now + FAR, company, warehouse)
        latest = now + FAR
        uses = [
            (use.start, min(use.stop, latest) + rest, use.quantity)
            for use in self._pan_drop_own(away[product], order)
        ]
        return full_days(
            uses, pieces - quantity, now, latest, company._pan_get_rental_tz()
        )

    def _to_markup_data(self, website):
        """Search engines get the price of the shortest period, and that it is for rent, instead of a sales price."""
        data = super()._to_markup_data(website)
        template = self.product_tmpl_id
        if not template._pan_is_only_rented() or "offers" not in data:
            return data
        price = template._pan_get_shortest_price(request.pricelist, self)
        if not price:
            del data["offers"]
            return data
        amount = template._pan_convert_web_price(price, website, self)
        data["offers"].update(
            {
                "price": amount,
                "businessFunction": "http://purl.org/goodrelations/v1#LeaseOut",
            }
        )
        if price.period_id.duration:
            data["offers"]["priceSpecification"] = {
                "@type": "UnitPriceSpecification",
                "price": amount,
                "priceCurrency": website.currency_id.name,
                "referenceQuantity": {
                    "@type": "QuantitativeValue",
                    "value": price.period_id.duration,
                    "unitCode": UNIT_CODES[price.period_id.unit],
                },
            }
        return data
