# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from markupsafe import Markup

from odoo import models
from odoo.http import request

HOURS = {"hour": 1, "day": 24, "week": 7 * 24, "month": 30 * 24, "year": 365 * 24}


class ProductTemplate(models.Model):
    _inherit = "product.template"

    def _pan_is_only_rented(self):
        self.ensure_one()
        return self.pan_rent_ok and not self.sale_ok

    def _website_show_quick_add(self):
        """A rental needs a period first, that is on the page of the product."""
        return not self._pan_is_only_rented() and super()._website_show_quick_add()

    def _pan_get_day_price(self, pricelist):
        """The price of a day, beside that of an hour."""
        if self._pan_get_shortest_price(pricelist).period_id.unit != "hour":
            return self.env["pan.rental.price"]
        return self._pan_get_web_prices(pricelist).filtered(
            lambda price: (
                price.period_id.unit == "day"
                and price.period_id.duration == 1
                and not price.period_id.overnight
            )
        )[:1]

    def _pan_get_shortest_price(self, pricelist):
        """The price of the shortest period, to show in the shop."""
        return self._pan_get_web_prices(pricelist)[:1]

    def _pan_get_web_prices(self, pricelist):
        """The shortest period first."""
        self.ensure_one()
        prices = self.sudo().pan_rental_price_ids.filtered(
            lambda price: (
                price.period_id
                and (not price.pricelist_id or price.pricelist_id == pricelist)
            )
        )
        prices = prices.filtered("pricelist_id") or prices
        return prices.sorted(
            lambda price: (
                price.period_id.unit_order,
                price.period_id.duration,
                price.price,
            )
        )

    def _pan_get_web_price(self, amount, website, product=None):
        """With or without taxes, as the shop shows its prices."""
        self.ensure_one()
        product_taxes = self.sudo().taxes_id._filter_taxes_by_company(
            website.company_id
        )
        return self._apply_taxes_to_price(
            amount,
            website.currency_id,
            product_taxes,
            request.fiscal_position.map_tax(product_taxes),
            product or self,
            website=website,
        )

    def _get_sales_prices(self, website):
        result = super()._get_sales_prices(website)
        for template in self:
            if not template.pan_rent_ok:
                continue
            if template._pan_is_only_rented():
                result[template.id].pop("base_price", None)
            if template.pan_deposit:
                result[template.id]["pan_deposit"] = template.currency_id._convert(
                    template.pan_deposit, website.currency_id, website.company_id
                )
            for name, price in (
                ("", template._pan_get_shortest_price(request.pricelist)),
                ("day_", template._pan_get_day_price(request.pricelist)),
            ):
                if not price:
                    continue
                amount = price.currency_id._convert(
                    price.price, website.currency_id, website.company_id, round=False
                )
                result[template.id].update(
                    {
                        f"pan_rental_{name}price": template._pan_get_web_price(
                            amount, website
                        ),
                        # A fixed price is for no period in particular.
                        f"pan_rental_{name}period": price.period_id.duration
                        and price.period_id.name,
                    }
                )
        return result

    def _pan_get_web_start(self):
        """How the page of the product starts: the period of the cart, or one to begin with."""
        self.ensure_one()
        cart = request.cart
        company = request.website.company_id
        if cart.pan_is_rental:
            period = cart.pan_rental_start, cart.pan_rental_stop
        else:
            shortest = self._pan_get_shortest_price(request.pricelist).period_id
            hours = shortest and shortest.duration * HOURS[shortest.unit] or 24
            period = company._pan_propose_web_period(hours)
        return company._pan_format_web_period(*period)

    def _get_combination_info(self, *args, **kwargs):
        info = super()._get_combination_info(*args, **kwargs)
        if self._pan_is_only_rented():
            # Its sales price is not a price: no Contact Us because it is 0.
            info["prevent_zero_price_sale"] = False
            info.update(
                self._get_sales_prices(request.website).get(self.id, {})
                if request
                else {}
            )
            info["pan_only_rented"] = True
        return info

    def _search_render_results_prices(self, mapping, combination_info):
        if not combination_info.get("pan_only_rented"):
            return super()._search_render_results_prices(mapping, combination_info)
        if "pan_rental_price" not in combination_info:
            return None, None
        price = self.env["ir.qweb.field.monetary"].value_to_html(
            combination_info["pan_rental_price"],
            {"display_currency": mapping["detail"]["display_currency"]},
        )
        if combination_info["pan_rental_period"]:
            price += Markup(" / %s") % combination_info["pan_rental_period"]
        return price, None
