# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models
from odoo.fields import Domain


def search_rentable_first(search, name, domain, operator, limit):
    """Looks twice: on a rental the chair goes before the chair protector, also when that one is a favorite."""
    domain = Domain(domain or Domain.TRUE)
    rentable = Domain("pan_rent_ok", "=", True)
    found = search(name, list(domain & rentable), operator, limit)
    rest = limit and limit - len(found)
    if limit and rest <= 0:
        return found
    return found + search(name, list(domain & ~rentable), operator, rest)


def add_rentable_first(products, order):
    """The same for the window with all products, which is also what a phone shows."""
    if not products.env.context.get("pan_rentable_first"):
        return order
    return f"pan_rent_ok desc, {order or products._order}"


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.model
    def name_search(self, name="", domain=None, operator="ilike", limit=100):
        search = super().name_search
        if self.env.context.get("pan_rentable_first"):
            return search_rentable_first(search, name, domain, operator, limit)
        return search(name, domain, operator, limit)

    @api.model
    def web_search_read(
        self,
        domain,
        specification,
        offset=0,
        limit=None,
        order=None,
        count_limit=None,
    ):
        order = add_rentable_first(self, order)
        return super().web_search_read(
            domain, specification, offset, limit, order, count_limit
        )


class ProductProduct(models.Model):
    _inherit = "product.product"

    @api.model
    def name_search(self, name="", domain=None, operator="ilike", limit=100):
        search = super().name_search
        if self.env.context.get("pan_rentable_first"):
            return search_rentable_first(search, name, domain, operator, limit)
        return search(name, domain, operator, limit)

    @api.model
    def web_search_read(
        self,
        domain,
        specification,
        offset=0,
        limit=None,
        order=None,
        count_limit=None,
    ):
        order = add_rentable_first(self, order)
        return super().web_search_read(
            domain, specification, offset, limit, order, count_limit
        )
