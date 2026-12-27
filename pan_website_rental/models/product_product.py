# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict
from datetime import timedelta

from odoo import fields, models
from odoo.addons.pan_rental.tools import (
    as_time,
    full_days,
    most_at_once,
    to_utc,
    to_wall,
)
from odoo.http import request

from .res_company import FAR

# The codes of UN/CEFACT, which search engines read.
UNIT_CODES = {"hour": "HUR", "day": "DAY", "week": "WEE", "month": "MON", "year": "ANN"}


def full_nights(uses, room, start, night, tz):
    """The days from ``start`` (UTC) on which nobody can come or leave, because more than ``room`` is away in the night
    before and in the night after it. ``uses`` and ``room`` as for ``full_days``, ``night``: the times of a night."""
    day = timedelta(days=1)
    around = defaultdict(list)
    for use in uses:
        first, last = (
            to_wall(moment, tz).replace(hour=0, minute=0, second=0, microsecond=0)
            for moment in (max(use[0], start), use[1])
        )
        evening = first - day
        while evening <= last:
            around[evening].append(use)
            evening += day

    def is_full(evening):
        begin = to_utc(evening + as_time(night[0]), tz)
        end = to_utc(evening + day + as_time(night[1]), tz)
        away = most_at_once(around[evening], max(begin, start), end)
        return round(away - room, 6) > 0

    today = to_wall(start, tz).replace(hour=0, minute=0, second=0, microsecond=0)
    full = {
        evening for evening in list(around) if evening >= today and is_full(evening)
    }
    return {
        evening.date()
        for evening in full
        # Nobody leaves today who still has to come.
        if evening == today or evening - day in full
    }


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
        if quantity < 1:
            offer["problem"] = self.env._("The quantity has to be 1 or more.")
            return offer
        start, stop, offer["problem"] = company._pan_read_web_period(
            start, stop, self._pan_is_by_night(request.pricelist)
        )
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

    def _pan_is_by_night(self, pricelist):
        """Whether all of these can only be rented by the night."""
        return bool(self) and all(
            product.product_tmpl_id._pan_get_web_nights(pricelist, product)[1]
            for product in self
        )

    def _pan_get_web_offers(self, first, last, order, quantity=1):
        """For the days a visitor chose, per product: ``{start, stop, total, free}``, with the price of one piece. What
        is not for rent then is not in it.

        The hours are those of the shop, and for a price by the night those of the night: the cheapest that is free
        wins. One search per pair of hours, not per product.
        """
        website = request.website
        company, tz = website.company_id, website.company_id._pan_get_rental_tz()
        days = company._pan_read_web_days(first, last, order)
        if not days:
            return {}
        is_one_day = days["first"] == days["last"]
        periods = {}

        def read(night, by_night):
            if (night, by_night) not in periods:
                days = company._pan_read_web_days(first, last, order, night, by_night)
                periods[night, by_night] = not days["problem"] and (
                    days["start"],
                    days["stop"],
                )
            return periods[night, by_night]

        offers, products = defaultdict(list), defaultdict(self.browse)
        for product in self:
            nights, by_night = product.product_tmpl_id._pan_get_web_nights(
                request.pricelist, product
            )
            if is_one_day and not by_night:
                # Back on the same day.
                nights = []
            found = {} if by_night else {read(None, False): None}
            found.update(dict.fromkeys(read(night, by_night) for night in nights))
            found.pop(False, None)
            if not found and by_night and not is_one_day and read(None, True):
                # Shorter than the shortest rental, unless somebody comes earlier.
                found[read(None, True)] = None
            for period in found:
                price = product._pan_get_rental_price(*period, request.pricelist, tz)[0]
                if (
                    period == read(None, False)
                    and len(found) > 1
                    and price.period_id._pan_is_by_night()
                ):
                    # Who pays by the night has the hours of the night.
                    continue
                total = product._pan_get_rental_total(
                    *period, request.pricelist, tz, website.currency_id, company
                )
                if total is not None:
                    offers[product].append((period, total))
                    products[period] |= product
        free = {
            period: those._pan_get_web_free_all(*period, order)
            for period, those in products.items()
        }
        result = {}
        for product, choices in offers.items():
            choices = [
                {
                    "start": period[0],
                    "stop": period[1],
                    "total": total,
                    "free": free[period][product] is None
                    or product.uom_id.compare(free[period][product], quantity) >= 0,
                }
                for period, total in choices
            ]
            result[product] = min(
                choices,
                key=lambda offer: (
                    not offer["free"],
                    website.currency_id.round(offer["total"]),
                ),
            )
        return result

    def _pan_format_web_length(self, start, stop):
        """What the price of a period is for: "2 nights" or "2 days"."""
        company = request.website.company_id
        price = self._pan_get_rental_price(
            start, stop, request.pricelist, company._pan_get_rental_tz()
        )[0]
        nights = company._pan_count_web_nights(start, stop, price.period_id)
        if nights:
            return (
                self.env._("1 night")
                if nights == 1
                else self.env._("%s nights", nights)
            )
        return company._pan_format_web_length(start, stop)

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
        room, tz = pieces - quantity, company._pan_get_rental_tz()
        nights, by_night = self.product_tmpl_id._pan_get_web_nights(
            request.pricelist, self
        )
        if by_night:
            # The shortest night of them.
            night = max(night[0] for night in nights), min(night[1] for night in nights)
            return full_nights(uses, room, now, night, tz)
        return full_days(uses, room, now, latest, tz)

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
