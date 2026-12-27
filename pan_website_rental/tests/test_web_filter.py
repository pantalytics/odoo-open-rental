# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import time
from datetime import timedelta

from lxml import html

from odoo import fields
from odoo.tests import tagged

from .common import WebRentalCase


@tagged("post_install", "-at_install")
class TestWebFilter(WebRentalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.trailer = cls.make_product(
            "Bike Trailer", {cls.day: 15}, pieces=1, website_published=True
        )
        cls.pump = cls.env["product.product"].create(
            {"name": "Bike Pump", "list_price": 8, "website_published": True}
        )

    def setUp(self):
        super().setUp()
        self.authenticate(None, None)

    def date(self, day):
        return str((self.tuesday + timedelta(days=day)).date())

    def shop(self, first=None, last=None, **params):
        if first is not None:
            params |= {"rental_from": first, "rental_to": last}
        page = self.url_open("/shop", params={"search": "Bike", **params})
        self.assertEqual(page.status_code, 200)
        return html.fromstring(page.text)

    def names(self, page):
        return sorted(
            " ".join(link.text_content().split())
            for link in page.xpath(
                "//*[contains(@class, 'o_wsale_products_item_title')]"
            )
        )

    def text(self, page):
        return " ".join(page.text_content().split())

    def test_free_only(self):
        """W11: what is not free or not for rent is left out, and counted out."""
        self.assertEqual(self.names(self.shop()), ["Bike", "Bike Pump", "Bike Trailer"])
        chosen = self.shop(self.date(0), self.date(2))
        self.assertEqual(self.names(chosen), ["Bike", "Bike Trailer"])
        self.make_order(
            self.trailer, 1, start=self.utc(10, day=1), days=3, confirm=True
        )
        self.assertEqual(self.names(self.shop(self.date(0), self.date(2))), ["Bike"])
        later = self.shop(self.date(10), self.date(12))
        self.assertEqual(self.names(later), ["Bike", "Bike Trailer"])
        self.make_order(self.bike, 2, start=self.utc(10, day=1), days=3, confirm=True)
        none = self.shop(self.date(0), self.date(2))
        self.assertEqual(self.names(none), [])
        self.assertIn("Nothing available on these days", self.text(none))

    def test_total_on_the_card(self):
        """The price of those days, as the page of the product says it."""
        text = self.text(self.shop(self.date(0), self.date(2)))
        self.assertRegex(text, r"40.00[^/]* / 2 days")
        self.assertRegex(text, r"30.00[^/]* / 2 days")
        self.assertNotIn("/ Hour", text)

    def test_no_price_then(self):
        """Without a price nobody can rent it."""
        self.trailer.pan_rental_price_ids.unlink()
        self.assertEqual(self.names(self.shop(self.date(0), self.date(2))), ["Bike"])

    def test_rented_and_sold(self):
        self.pump.write({"pan_rent_ok": True})
        self.env["pan.rental.price"].create(
            {
                "product_tmpl_id": self.pump.product_tmpl_id.id,
                "period_id": self.day.id,
                "price": 2,
            }
        )
        self.pump.pan_rental_pieces = 1
        page = self.shop(self.date(0), self.date(1))
        self.assertIn("Bike Pump", self.names(page))
        self.assertRegex(self.text(page), r"8.00.* Rent: \D*2.00[^/]* / 1 day")

    def test_buy_is_not_rent(self):
        """W25: rented and sold: Buy is the second button, and does not come along with chosen days."""
        self.pump.pan_rent_ok = True

        def button(product):
            page = html.fromstring(self.url_open(product.website_url).text)
            [link] = page.xpath("//a[@id='add_to_cart']")
            return " ".join(link.text_content().split()), link.get("class").split()

        name, classes = button(self.pump)
        self.assertEqual(name, "Buy")
        self.assertIn("btn-outline-primary", classes)
        self.assertNotIn("btn-primary", classes)
        self.pump.pan_rent_ok = False
        name, classes = button(self.pump)
        self.assertEqual(name, "Add to cart")
        self.assertIn("btn-primary", classes)
        # In the shop.
        self.pump.pan_rent_ok = True
        self.env["pan.rental.price"].create(
            {
                "product_tmpl_id": self.pump.product_tmpl_id.id,
                "period_id": self.day.id,
                "price": 2,
            }
        )
        buttons = "//button[contains(@class, 'a-submit')][@title='Add to cart']"
        self.assertTrue(self.shop().xpath(buttons))
        chosen = self.shop(self.date(0), self.date(1))
        self.assertIn("Bike Pump", self.names(chosen))
        self.assertFalse(chosen.xpath(buttons))

    def test_the_cart_says_which(self):
        """W25: what is rented, for which days, and what is bought."""
        self.buy(self.pump)

        def lines():
            page = html.fromstring(self.url_open("/shop/cart").text)
            return [
                self.text(line)
                for line in page.xpath("//div[contains(@class, 'o_cart_product ')]")
            ]

        [bought] = lines()
        self.assertNotIn("Buy", bought)
        self.pump.pan_rent_ok = True
        self.assertIn("Buy", lines()[0])
        self.pump.pan_rent_ok = False
        self.rent(self.at(10), self.at(10, day=2))
        bought, rented = lines()
        self.assertRegex(bought, "Bike Pump .* Buy ")
        start, stop = self.cart()._pan_format_period()
        self.assertIn(f"Rent {start} - {stop}", rented)

    def test_period_goes_along(self):
        """Into the links of the cards, the other filters, and the page of the product."""
        page = self.shop(self.date(0), self.date(2))
        query = f"rental_from={self.date(0)}&rental_to={self.date(2)}"
        links = [link for link in page.xpath("//a/@href") if "/shop/bike-" in link]
        self.assertTrue(links)
        self.assertTrue(all(query in link for link in links), links)
        product = html.fromstring(self.url_open(links[0]).text)
        fields = product.xpath("//div[contains(@class, 'o_pan_period')]")[0]
        self.assertEqual(fields.get("data-start"), self.at(10))
        self.assertEqual(fields.get("data-stop"), self.at(10, day=2))
        # One day: that day.
        product = html.fromstring(
            self.url_open(
                f"{self.bike.website_url}?rental_from={self.date(0)}&rental_to={self.date(0)}"
            ).text
        )
        fields = product.xpath("//div[contains(@class, 'o_pan_period')]")[0]
        self.assertEqual(fields.get("data-start"), self.at(10))
        self.assertEqual(fields.get("data-stop"), self.at(17))

    def test_refused_days(self):
        """W13: a closed day says so, and hides nothing."""
        self.company.pan_closed_tue = True
        page = self.shop(self.date(0), self.date(2))
        self.assertIn("closed on Tuesday", self.text(page))
        self.assertEqual(len(self.names(page)), 3)
        self.company.pan_closed_tue = False
        page = self.shop(self.date(2), self.date(0))
        self.assertIn("after", self.text(page))
        page = self.shop(
            str(fields.Date.today() - timedelta(days=9)),
            str(fields.Date.today() - timedelta(days=7)),
        )
        self.assertIn("past", self.text(page))
        self.assertIn("far", self.text(self.shop(self.date(0), "9999-01-01")))

    def test_forged_days(self):
        """What are no days is no filter, and does not come back on the page."""
        for first, last in (
            ("'; drop", "x"),
            ("<script>pan</script>", self.date(2)),
            ("", self.date(2)),
            ("0000-00-00", "2031-02-31"),
        ):
            page = self.shop(first, last)
            self.assertEqual(len(self.names(page)), 3, (first, last))
            self.assertFalse(page.xpath("//*[contains(@class, 'o_pan_shop_days')]"))
        self.assertEqual(
            self.url_open(
                f"{self.bike.website_url}?rental_from=x&rental_to=%00"
            ).status_code,
            200,
        )

    def test_own_cart(self):
        """The cart of this visitor does not hide its own bikes from them; another visitor sees them too."""
        self.trailer.pan_rental_pieces = 1
        self.rent(self.at(10), self.at(10, day=2), product=self.trailer)
        page = self.shop(self.date(0), self.date(2))
        self.assertEqual(self.names(page), ["Bike", "Bike Trailer"])

    def test_cart_hours(self):
        """The days of the cart are those of the cart, with its own hours."""
        self.rent(self.at(14), self.at(15, day=1))
        page = html.fromstring(
            self.url_open(
                f"{self.bike.website_url}?rental_from={self.date(0)}&rental_to={self.date(1)}"
            ).text
        )
        fields = page.xpath("//div[contains(@class, 'o_pan_period')]")[0]
        self.assertEqual(fields.get("data-start"), self.at(14))

    def test_option(self):
        """W16: off in the website editor: no fields, and no filter by its address either."""
        self.assertTrue(self.shop().xpath("//*[contains(@class, 'o_pan_rent_filter')]"))
        self.website.with_context(website_id=self.website.id).viewref(
            "pan_website_rental.filter_rental_date"
        ).active = False
        page = self.shop(self.date(0), self.date(2))
        self.assertFalse(page.xpath("//*[contains(@class, 'o_pan_rent_filter')]"))
        self.assertEqual(len(self.names(page)), 3)

    def test_nothing_for_rent(self):
        """A shop without anything for rent has no such filter."""
        self.env["product.template"].search([("pan_rent_ok", "=", True)]).write(
            {"website_published": False}
        )
        page = self.shop()
        self.assertFalse(page.xpath("//*[contains(@class, 'o_pan_rent_filter')]"))

    def test_speed(self):
        """W18: 500 bikes, each rented out now and then."""
        products = self.env["product.product"].create(
            [
                {
                    "name": f"Bike {number:03}",
                    "pan_rent_ok": True,
                    "sale_ok": False,
                    "taxes_id": False,
                    "website_published": True,
                }
                for number in range(500)
            ]
        )
        products.pan_rental_pieces = 2
        self.env["pan.rental.price"].create(
            [
                {
                    "product_tmpl_id": product.product_tmpl_id.id,
                    "period_id": self.day.id,
                    "price": 10,
                }
                for product in products
            ]
        )
        for number in range(0, 500, 50):
            self.env["sale.order"].create(
                {
                    "partner_id": self.partner.id,
                    "company_id": self.company.id,
                    "pan_is_rental": True,
                    "pan_rental_start": self.utc(10),
                    "pan_rental_stop": self.utc(10, day=4),
                    "order_line": [
                        (0, 0, {"product_id": product.id, "product_uom_qty": 2})
                        for product in products[number : number + 25]
                    ],
                }
            ).action_confirm()
        self.env.flush_all()
        self.shop()
        counts, times = [], []
        for params in ((), (self.date(1), self.date(2))):
            self.env.invalidate_all()
            queries, start = self.cr.sql_log_count, time.monotonic()
            page = self.shop(*params)
            times.append(time.monotonic() - start)
            counts.append(self.cr.sql_log_count - queries)
        self.assertIn("/ 1 day", self.text(page))
        # Not a query per product.
        self.assertLess(counts[1] - counts[0], 60)
        self.assertLess(times[1] - times[0], 5)
