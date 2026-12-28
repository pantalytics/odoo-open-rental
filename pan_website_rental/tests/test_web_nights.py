# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from lxml import html

from odoo.tests import tagged

from .common import WebRentalCase


@tagged("post_install", "-at_install")
class TestWebNights(WebRentalCase):
    """What is rented by the night has the hours of the night. A room: from 16:00 to 10:00."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.room = cls.make_stay("Room", {cls.night: 100})
        cls.weekend = cls.env.ref("pan_rental.period_weekend")

    @classmethod
    def make_stay(cls, name, prices, pieces=1):
        return cls.make_product(
            f"Bike Hotel {name}",
            prices,
            pieces=pieces,
            type="service",
            website_published=True,
        )

    def setUp(self):
        super().setUp()
        self.authenticate(None, None)

    def date(self, day):
        return str((self.tuesday + timedelta(days=day)).date())

    def page(self, product, first=None, last=None):
        """The period the page of the product starts with."""
        params = {}
        if first is not None:
            params = {"rental_from": self.date(first), "rental_to": self.date(last)}
        page = html.fromstring(self.url_open(product.website_url, params=params).text)
        fields = page.xpath("//div[contains(@class, 'o_pan_period')]")[0]
        return fields.get("data-start"), fields.get("data-stop")

    def card(self, product, first, last):
        """The price on its card in the shop, None when it is not there."""
        page = html.fromstring(
            self.url_open(
                "/shop",
                params={
                    "search": product.name,
                    "rental_from": self.date(first),
                    "rental_to": self.date(last),
                },
            ).text
        )
        prices = page.xpath("//div[contains(@class, 'product_price')]")
        return " ".join(prices[0].text_content().split()) if prices else None

    def by_days(self, product, first, last, **params):
        return self.offer(
            self.at(0, first), self.at(0, last), product, by_days=True, **params
        )

    def check(self, product, days, price, length, hours):
        """The card, the page, other days on the page, and the cart: one price."""
        first, last = days
        period = self.at(hours[0], first), self.at(hours[1], last)
        self.assertRegex(self.card(product, *days), rf"^\D*{price}\.00\D* / {length}$")
        self.assertEqual(self.page(product, *days), period)
        offer = self.by_days(product, *days)
        self.assertEqual((offer["start"], offer["stop"]), period)
        self.assertIn(f"{price}.00", offer["total"])
        self.assertFalse(offer["problem"])
        self.assertEqual(self.offer(*period, product)["total"], offer["total"])
        self.rent(*period, product=product)
        self.assertEqual(self.cart().amount_total, price)
        self.opener.cookies.clear()
        self.authenticate(None, None)

    def test_nights(self):
        """W20: Tuesday to Thursday is two nights."""
        self.check(self.room, (0, 2), 200, "2 nights", (16, 10))
        self.check(self.room, (0, 1), 100, "1 night", (16, 10))

    def test_the_counter_charges_the_same(self):
        """Whatever the hours: the nights are counted by date."""
        for hours, last, price, length in (
            ((10, 10), 1, 100, "1 night"),
            ((15, 11), 1, 100, "1 night"),
            ((10, 17), 2, 200, "2 nights"),
        ):
            period = self.at(hours[0]), self.at(hours[1], last)
            self.assertIn(f"{price}.00", self.offer(*period, self.room)["total"])
            self.rent(*period, product=self.room)
            self.assertEqual(self.cart().amount_total, price)
            order = self.make_order(
                self.room,
                start=self.utc(hours[0]),
                pan_rental_stop=self.utc(hours[1], last),
            )
            self.assertEqual(order.amount_total, price)
            self.assertEqual(order.pan_rental_duration, length)
            self.assertEqual(self.cart().pan_rental_duration, length)
            self.opener.cookies.clear()
            self.authenticate(None, None)

    def test_weekend(self):
        """W20: a weekend from Friday 12:00 to Monday 10:00 is one weekend."""
        cottage = self.make_stay("Cottage", {self.weekend: 300})
        self.check(cottage, (3, 6), 300, "3 nights", (12, 10))

    def test_day_is_cheaper(self):
        """W21: a price per day and one per night: the cheapest of the two, with its own hours."""
        cabin = self.make_stay("Cabin", {self.day: 40, self.night: 60})
        self.check(cabin, (0, 2), 80, "2 days", (10, 10))

    def test_night_is_cheaper(self):
        cabin = self.make_stay("Cabin", {self.day: 60, self.night: 40})
        self.check(cabin, (0, 2), 80, "2 nights", (16, 10))
        # One day is a day, nobody sleeps there.
        self.assertEqual(self.page(cabin, 0, 0), (self.at(10), self.at(17)))

    def test_same_price(self):
        """As dear by the day: then they have it longest."""
        cabin = self.make_stay("Cabin", {self.day: 50, self.night: 50})
        self.check(cabin, (0, 2), 100, "2 days", (10, 10))

    def test_one_day(self):
        """One day chosen: until the next morning."""
        self.assertEqual(self.page(self.room, 0, 0), (self.at(16), self.at(10, 1)))
        self.assertIn("100.00", self.card(self.room, 0, 0))

    def test_proposal(self):
        """Without days: one night, for the price on the page."""
        cottage = self.make_stay("Cottage", {self.weekend: 300})
        for product, hours, nights, price in (
            (self.room, "16:00", 1, "100.00"),
            (cottage, "12:00", 3, "300.00"),
        ):
            start, stop = self.page(product)
            self.assertEqual((start[11:], stop[11:]), (hours, "10:00"))
            self.assertIn(price, self.offer(start, stop, product)["total"])
            company = self.company
            walls = company._pan_read_wall(start), company._pan_read_wall(stop)
            self.assertEqual((walls[1].date() - walls[0].date()).days, nights)

    def test_shortest(self):
        """A shortest rental of a day is a night, and of a week seven of them."""
        self.company.write({"pan_rental_min_duration": 1, "pan_rental_min_unit": "day"})
        self.check(self.room, (0, 1), 100, "1 night", (16, 10))
        self.company.pan_rental_min_unit = "week"
        self.assertIn("1 week", self.by_days(self.room, 0, 6)["problem"])
        self.check(self.room, (0, 7), 700, "7 nights", (16, 10))
        self.assertFalse(self.offer(*self.page(self.room), self.room)["problem"])
        # The bike goes by the clock, as before.
        self.assertIn("1 week", self.offer(16, self.at(10, 7))["problem"])
        # A night is 18 hours: with 20 they have to come earlier.
        self.company.write(
            {"pan_rental_min_duration": 20, "pan_rental_min_unit": "hour"}
        )
        self.assertEqual(self.page(self.room, 0, 1), (self.at(10), self.at(10, 1)))

    def test_closed(self):
        """Nobody can leave on Wednesday: not in the shop, and the page says why."""
        self.company.pan_closed_wed = True
        self.assertIsNone(self.card(self.room, 0, 0))
        start, stop = self.page(self.room, 0, 0)
        self.assertEqual((start, stop), (self.at(16), self.at(10, 1)))
        self.assertIn("Wednesday", self.offer(start, stop, self.room)["problem"])

    def test_after_another_guest(self):
        """One leaves at 10:00 and the next one comes at 16:00: also with three hours of cleaning."""
        cabin = self.make_stay("Cabin", {self.day: 40, self.night: 60})
        cabin.pan_preparation_hours = 3
        self.make_order(
            cabin, 1, start=self.utc(16, -2), pan_rental_stop=self.utc(10), confirm=True
        )
        # By the day it is cheaper, but not free at 10:00.
        self.check(cabin, (0, 2), 80, "1 day, 18 hours", (16, 10))

    def test_variants(self):
        """The hours are those of the variant."""
        attribute = self.env["product.attribute"].create(
            {
                "name": "Stay",
                "value_ids": [(0, 0, {"name": name}) for name in ("Tent", "Bed")],
            }
        )
        template = self.env["product.template"].create(
            {
                "name": "Bike Hotel Bed",
                "pan_rent_ok": True,
                "sale_ok": False,
                "taxes_id": False,
                "website_published": True,
                "attribute_line_ids": [
                    (
                        0,
                        0,
                        {
                            "attribute_id": attribute.id,
                            "value_ids": [(6, 0, attribute.value_ids.ids)],
                        },
                    )
                ],
            }
        )
        tent, bed = template.product_variant_ids
        (tent + bed).pan_rental_pieces = 1
        self.env["pan.rental.price"].create(
            [
                {
                    "product_tmpl_id": template.id,
                    "product_ids": [(6, 0, variant.ids)],
                    "period_id": period.id,
                    "price": price,
                }
                for variant, period, price in (
                    (tent, self.day, 30),
                    (bed, self.night, 100),
                )
            ]
        )
        self.assertEqual(self.by_days(tent, 0, 2)["start"], self.at(10))
        offer = self.by_days(bed, 0, 2)
        self.assertEqual(offer["start"], self.at(16))
        self.assertIn("200.00", offer["total"])
        self.assertRegex(self.card(template, 0, 2), r"From \D*60.00\D* / 2 days")

    def test_calendar(self):
        """W22: a day on which nobody can come or leave is struck through."""

        def days():
            return self.ask("/shop/rent/days", product_id=self.room.id)

        def stay(first, last):
            self.make_order(
                self.room,
                1,
                start=self.utc(16, first),
                pan_rental_stop=self.utc(10, last),
                confirm=True,
            )

        # Wednesday: one leaves and one comes, and no night is left.
        stay(0, 1)
        self.assertEqual(days(), [])
        stay(1, 2)
        self.assertEqual(days(), [self.date(1)])
        self.assertFalse(self.by_days(self.room, 2, 3)["problem"])
        self.assertFalse(self.by_days(self.room, -1, 0)["problem"])
        self.assertTrue(self.by_days(self.room, 0, 1)["problem"])
        # Two rooms: two others are needed.
        self.room.pan_rental_pieces = 2
        self.assertEqual(days(), [])

    def test_by_days_of_the_cart(self):
        """The days of the cart keep its hours."""
        self.rent(self.at(18), self.at(9, 1), product=self.room)
        offer = self.by_days(self.room, 0, 1)
        self.assertEqual((offer["start"], offer["stop"]), (self.at(18), self.at(9, 1)))

    def test_move_the_cart(self):
        """In the cart a day more is a night more."""
        self.rent(self.at(16), self.at(10, 1), product=self.room)
        self.company.write({"pan_rental_min_duration": 2, "pan_rental_min_unit": "day"})
        problem = self.ask("/shop/rent/period", start=self.at(16), stop=self.at(10, 1))[
            "problem"
        ]
        self.assertIn("2 days", problem)
        answer = self.ask("/shop/rent/period", start=self.at(16), stop=self.at(10, 2))
        self.assertFalse(answer["problem"])
        self.assertEqual(self.cart().amount_total, 200)
        self.assertFalse(self.cart()._pan_get_cart_problem())
