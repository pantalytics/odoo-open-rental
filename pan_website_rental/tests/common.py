# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta

from odoo.addons.pan_rental.tests.common import RentalCase
from odoo.tests import HttpCase


class Refused(Exception):
    """The words of the server."""


class WebRentalCase(RentalCase, HttpCase):
    """The shop of the company, and visitors with a browser of their own."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env.ref("website.default_website")
        # Another company cannot take a website that has its public user in the first one.
        cls.website.user_id.sudo().write(
            {
                "company_ids": [(4, cls.company.id)],
                "company_id": cls.company.id,
            }
        )
        cls.website.company_id = cls.company
        # Whatever the database has already.
        cls.env["product.template"].search([("name", "ilike", "bike")]).write(
            {"website_published": False}
        )
        cls.bike = cls.make_product(
            "Bike", {cls.hour: 5, cls.day: 20}, pieces=2, website_published=True
        )
        cls.helmet = cls.env["product.product"].create(
            {
                "name": "Helmet",
                "list_price": 30,
                "taxes_id": False,
                "website_published": True,
            }
        )
        # Tuesday in a year or so, never in the past.
        now = datetime.now()
        day = datetime(now.year + 1, 6, 1)
        cls.tuesday = day + timedelta(days=(1 - day.weekday()) % 7)

    def at(self, hour, day=0):
        """What the browser sends: the clock of the shop."""
        if isinstance(hour, str):
            return hour
        moment = self.tuesday + timedelta(days=day, hours=hour)
        return moment.strftime("%Y-%m-%dT%H:%M")

    def utc(self, hour, day=0):
        # Amsterdam in June.
        return self.tuesday + timedelta(days=day, hours=hour - 2)

    def ask(self, route, **params):
        answer = self.url_open(
            route, json={"jsonrpc": "2.0", "method": "call", "params": params}
        ).json()
        if "error" in answer:
            raise Refused(answer["error"]["data"]["message"])
        return answer.get("result")

    def offer(self, start=10, stop=13, product=None, quantity=1, **params):
        values = {
            "product_id": (product or self.bike).id,
            "start": self.at(start),
            "stop": self.at(stop),
            "quantity": quantity,
            **params,
        }
        return self.ask("/shop/rent/offer", **values)

    def rent(self, start=10, stop=13, product=None, quantity=1, **params):
        product = product or self.bike
        return self.ask(
            "/shop/cart/add",
            product_template_id=product.product_tmpl_id.id,
            product_id=product.id,
            quantity=quantity,
            pan_rental_start=self.at(start),
            pan_rental_stop=self.at(stop),
            **params,
        )

    def buy(self, product, quantity=1, **params):
        return self.ask(
            "/shop/cart/add",
            product_template_id=product.product_tmpl_id.id,
            product_id=product.id,
            quantity=quantity,
            **params,
        )

    def cart(self):
        """The cart that was touched last."""
        self.env.invalidate_all()
        return self.env["sale.order"].search(
            [("website_id", "=", self.website.id)], order="id desc", limit=1
        )
