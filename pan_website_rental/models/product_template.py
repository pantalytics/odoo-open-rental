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

    def _pan_get_shortest_price(self, pricelist, product=None):
        """The price of the shortest period, to show in the shop."""
        return self._pan_get_web_prices(pricelist, product)[:1]

    def _pan_get_web_prices(self, pricelist, product=None):
        """The shortest period first. With a variant only its own, those that name it before the others."""
        self.ensure_one()
        prices = self.sudo().pan_rental_price_ids.filtered(
            lambda price: (
                price.period_id
                and (not price.pricelist_id or price.pricelist_id == pricelist)
                and (
                    not product
                    or not price.product_ids
                    or product.id in price.product_ids.ids
                )
            )
        )
        prices = prices.filtered("pricelist_id") or prices
        if product:
            prices = prices.filtered("product_ids") or prices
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

    def _pan_convert_web_price(self, price, website, product=None):
        """The amount of a rental price as the shop shows it."""
        amount = price.currency_id._convert(
            price.price, website.currency_id, website.company_id, round=False
        )
        return self._pan_get_web_price(amount, website, product)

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
                result[template.id].update(
                    {
                        f"pan_rental_{name}price": template._pan_convert_web_price(
                            price, website
                        ),
                        f"pan_rental_{name}period": price._pan_get_web_period(),
                    }
                )
        return result

    def _pan_get_web_totals(self, start, stop, order):
        """What is free for a period: ``{product: [(variant, price of one piece)]}``. What is not for rent then, or not
        free, is not in it. One search for all of them."""
        website = request.website
        company = website.company_id
        tz = company._pan_get_rental_tz()
        variants = self.filtered("pan_rent_ok").product_variant_ids
        free = variants._pan_get_web_free_all(start, stop, order)
        result = {}
        for variant in variants:
            if (
                free[variant] is not None
                and variant.uom_id.compare(free[variant], 1) < 0
            ):
                continue
            total = variant._pan_get_rental_total(
                start, stop, request.pricelist, tz, website.currency_id, company
            )
            if total is not None:
                result.setdefault(variant.product_tmpl_id, []).append((variant, total))
        return result

    def _pan_get_web_totals_shown(self, start, stop, order):
        """For the cards of one page: the lowest price for the period, and whether another variant costs more."""
        website = request.website
        result = {}
        for template, totals in self._pan_get_web_totals(start, stop, order).items():
            amounts = {
                website.currency_id.round(
                    template._pan_get_web_price(total, website, variant)
                )
                for variant, total in totals
            }
            result[template.id] = {
                "pan_rental_total": min(amounts),
                "pan_rental_from": len(amounts) > 1,
            }
        return result

    def _pan_get_web_start(self, first=None, last=None):
        """How the page of the product starts: the days chosen in the shop, the period of the cart, or one to begin
        with."""
        self.ensure_one()
        cart = request.cart
        company = request.website.company_id
        days = company._pan_read_web_days(first, last, cart)
        if days and days["start"]:
            period = days["start"], days["stop"]
        elif cart.pan_is_rental:
            period = cart.pan_rental_start, cart.pan_rental_stop
        else:
            shortest = self._pan_get_shortest_price(request.pricelist).period_id
            hours = shortest and shortest.duration * HOURS[shortest.unit] or 24
            period = company._pan_propose_web_period(hours)
        return company._pan_format_web_period(*period)

    def _get_combination_info(self, *args, **kwargs):
        info = super()._get_combination_info(*args, **kwargs)
        if not request or not self._pan_is_only_rented():
            return info
        # Its sales price is not a price: wherever the shop shows one, it is that of the shortest period.
        website = request.website
        variant = self.env["product.product"].browse(info["product_id"])
        price = self._pan_get_shortest_price(request.pricelist, variant)
        amount = self._pan_convert_web_price(price, website, variant) if price else 0.0
        info.update(self._get_sales_prices(website)[self.id])
        info.update(
            {
                "price": amount,
                "list_price": amount,
                "has_discounted_price": False,
                "compare_list_price": 0,
                "base_unit_price": 0,
                # Without any price: no amount, and Contact Us.
                "prevent_zero_price_sale": not price,
                "pan_only_rented": True,
                "pan_rental_price": amount,
                "pan_rental_period": price._pan_get_web_period(),
            }
        )
        if "product_tracking_info" in info:
            info["product_tracking_info"]["price"] = amount
        return info

    def _search_render_results_prices(self, mapping, combination_info):
        if not combination_info.get("pan_only_rented"):
            return super()._search_render_results_prices(mapping, combination_info)
        if combination_info["prevent_zero_price_sale"]:
            return None, None
        price = self.env["ir.qweb.field.monetary"].value_to_html(
            combination_info["pan_rental_price"],
            {"display_currency": mapping["detail"]["display_currency"]},
        )
        period = combination_info["pan_rental_period"]
        return Markup("%s / %s") % (price, period) if period else price, None
