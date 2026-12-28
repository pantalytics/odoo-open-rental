# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import Refused, WebRentalCase

NONSENSE = ("abc", "", None, {"a": 1}, [1], [], 1e30, -(10**30), True, "1e9")


@tagged("post_install", "-at_install")
class TestWebForged(WebRentalCase):
    """W23: whatever a browser sends, the answer is one of the shop and never an error of the server."""

    def setUp(self):
        super().setUp()
        self.authenticate(None, None)

    def test_quantity(self):
        """What is no number is one."""
        self.make_order(self.bike, 1, start=self.utc(10), days=3, confirm=True)
        one = self.offer()
        self.assertFalse(one["problem"])
        for quantity in ("abc", "", None, {"a": 1}, [1], "1e9"):
            self.assertEqual(self.offer(quantity=quantity), one, quantity)
            days = self.ask(
                "/shop/rent/days", product_id=self.bike.id, quantity=quantity
            )
            self.assertEqual(days, [], quantity)
        for quantity in (1e30, 10**30):
            self.assertIn("Only 1", self.offer(quantity=quantity)["problem"])
            self.ask("/shop/rent/days", product_id=self.bike.id, quantity=quantity)

    def test_less_than_one(self):
        """W27: 0 and -3 are numbers, and nobody can rent them."""
        for quantity in (0, -3, "-3"):
            offer = self.offer(quantity=quantity)
            self.assertIn("1 or more", offer["problem"])
            self.assertFalse(offer["total"])
            self.assertEqual(
                self.ask("/shop/rent/days", product_id=self.bike.id, quantity=quantity),
                [],
            )
        with self.assertRaisesRegex(Refused, "1 or more"):
            self.rent(quantity=-3)
        self.assertFalse(
            self.env["sale.order.line"].search([("product_id", "=", self.bike.id)])
        )

    def test_product(self):
        for product in (*NONSENSE, 2**31, 2**63, 0, -1):
            if product is True:
                # The first product there ever was, whatever that is.
                continue
            offer = self.offer(product_id=product)
            self.assertIn("not for rent", offer["problem"], product)
            self.assertEqual(self.ask("/shop/rent/days", product_id=product), [])
        self.assertIn("not for rent", self.ask("/shop/rent/offer")["problem"])

    def test_period(self):
        self.rent()
        before = self.cart().pan_rental_start
        for moment in (
            *NONSENSE,
            "9999-12-31T23:59",
            "0001-01-01T00:00",
            "2031-02-31T10:00",
        ):
            for start, stop in ((moment, moment), (self.at(10), moment)):
                period = {"start": start, "stop": stop}
                for by_days in (False, True, "x", {}):
                    answer = self.ask(
                        "/shop/rent/offer",
                        product_id=self.bike.id,
                        by_days=by_days,
                        **period,
                    )
                    self.assertTrue(answer["problem"], (period, by_days))
                self.assertTrue(self.ask("/shop/rent/period", **period)["problem"])
        self.assertTrue(self.ask("/shop/rent/period")["problem"])
        self.assertEqual(self.cart().pan_rental_start, before)

    def test_nights(self):
        """The last day there is has no next morning."""
        room = self.make_product(
            "Bike Hotel", {self.night: 100}, pieces=1, website_published=True
        )
        for day in ("9999-12-31", "0001-01-01", "x"):
            self.assertTrue(self.offer(day, day, room, by_days=True)["problem"])
            page = self.url_open(
                room.website_url, params={"rental_from": day, "rental_to": day}
            )
            self.assertEqual(page.status_code, 200)
