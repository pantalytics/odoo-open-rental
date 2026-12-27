# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from lxml import html

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger
from odoo.tools.safe_eval import safe_eval

from .common import Refused, WebRentalCase


@tagged("post_install", "-at_install")
class TestWebsiteRental(WebRentalCase):
    def setUp(self):
        super().setUp()
        self.authenticate(None, None)

    def assertRefused(self, words, call, *args, **kwargs):
        with mute_logger("odoo.http"), self.assertRaises(Refused) as refused:
            call(*args, **kwargs)
        self.assertIn(words, str(refused.exception))

    # ---------------------------------------------------------------------------------- the page of a product

    def test_offer(self):
        """W01: three hours cost three hours, five hours a day."""
        offer = self.offer(10, 13)
        self.assertFalse(offer["problem"])
        self.assertIn("15.00", offer["total"])
        self.assertIn("20.00", self.offer(10, 15)["total"])
        self.assertIn("30.00", self.offer(10, 13, quantity=2)["total"])

    def test_offer_not_free(self):
        self.assertIn("Only 2", self.offer(quantity=3)["problem"])
        self.make_order(
            self.bike,
            2,
            start=self.utc(12),
            days=1,
            confirm=True,
        )
        self.assertIn("Not available", self.offer(10, 13)["problem"])
        self.assertFalse(self.offer(10, 12)["problem"])

    def test_offer_refused(self):
        """W04."""
        self.assertIn("after", self.offer(13, 10)["problem"])
        self.assertIn("Choose", self.offer(start="")["problem"])
        self.assertIn("Choose", self.offer(start="'; drop")["problem"])
        self.assertIn("past", self.offer(start="2025-01-01T10:00")["problem"])
        self.assertIn("far", self.offer(stop="9999-01-01T10:00")["problem"])
        self.company.pan_closed_tue = True
        self.assertIn("closed on Tuesday", self.offer()["problem"])
        self.company.pan_closed_tue = False
        self.company.pan_closed_wed = True
        self.assertFalse(self.offer()["problem"])
        self.assertIn("Wednesday", self.offer(stop=self.at(10, day=1))["problem"])
        self.assertFalse(self.offer(stop=self.at(10, day=2))["problem"])
        self.company.pan_rental_min_duration = 4
        self.assertIn("4 hours", self.offer()["problem"])

    def test_offer_of_something_hidden(self):
        """What is not published, not for rent or not there gives nothing away."""
        self.assertIn("not for rent", self.offer(product=self.helmet)["problem"])
        self.bike.website_published = False
        offer = self.offer()
        self.assertIn("not for rent", offer["problem"])
        self.assertFalse(offer["total"])
        self.assertTrue(self.offer(product_id=99999999)["problem"])

    def test_pages(self):
        """A visitor can open the page of something that is only rented, and the shop says what it costs."""
        page = self.url_open(self.bike.website_url)
        self.assertEqual(page.status_code, 200)
        self.assertIn("o_pan_rent_add", page.text)
        self.assertNotIn("o_pan_rent_add", self.url_open(self.helmet.website_url).text)
        self.assertIn('"price": 5.0', page.text)
        shop = self.url_open("/shop?search=Bike").text
        self.assertIn("Bike", shop)
        self.assertIn("/ Hour", shop)

    def test_shop_price(self):
        """No old price struck through beside the rental price: a sales price is not what it was before."""
        self.env["product.pricelist"].search([]).item_ids.unlink()
        self.env["product.pricelist.item"].create(
            {
                "pricelist_id": self.website.pricelist_ids[:1].id
                or self.env["product.pricelist"].create({"name": "Shop"}).id,
                "compute_price": "percentage",
                "percent_price": 10,
            }
        )
        self.bike.list_price = 1
        page = self.url_open("/shop?search=Bike").text
        self.assertIn("/ Hour", page)
        self.assertNotIn("<del", page)

    def test_prevent_zero_price(self):
        """A shop that hides products without a sales price still rents them out."""
        self.website.prevent_zero_price_sale = True
        self.assertFalse(self.offer()["problem"])
        self.rent()
        self.assertTrue(self.cart()._is_cart_ready())

    # ----------------------------------------------------------------------------------------------- the cart

    def test_rent(self):
        """W01: in the cart with the period, at the server's price."""
        self.rent()
        cart = self.cart()
        self.assertTrue(cart.pan_is_rental)
        self.assertEqual(cart.pan_rental_start, self.utc(10))
        self.assertEqual(cart.pan_rental_stop, self.utc(13))
        self.assertTrue(cart.order_line.pan_is_rental)
        self.assertEqual(cart.amount_total, 15)
        page = self.url_open("/shop/cart").text
        self.assertIn("o_pan_rent_period", page)
        self.assertIn(self.at(10), page)
        self.rent()
        self.assertEqual(self.cart().order_line.product_uom_qty, 2)
        self.assertRefused("Not available", self.rent)
        self.assertEqual(self.cart().order_line.product_uom_qty, 2)

    def test_own_price(self):
        """W05: a price, a flag or a period of their own."""
        self.rent(price_unit=0.01, pan_is_rental=False, discount=100)
        self.assertEqual(self.cart().amount_total, 15)
        self.assertRefused("after", self.rent, start=13, stop=10)
        self.assertRefused("Only 1", self.rent, quantity=5)
        self.assertRefused("Choose", self.buy, self.bike)
        self.assertRefused("not for rent", self.rent, product=self.helmet)
        self.company.pan_closed_tue = True
        self.assertRefused("closed", self.rent)
        self.assertEqual(self.cart().amount_total, 15)

    def test_one_period(self):
        self.rent()
        self.assertIn("Your cart is for", self.offer(11, 14)["problem"])
        self.assertRefused("Your cart is for", self.rent, 11, 14)
        self.assertEqual(self.cart().pan_rental_start, self.utc(10))

    def test_bought_beside_rented(self):
        """W06: bought stays bought, before and after the rental comes in."""
        self.buy(self.helmet)
        self.rent()
        self.buy(self.helmet)
        cart = self.cart()
        self.assertEqual(cart.amount_total, 75)
        self.assertEqual(
            cart.order_line.filtered("pan_is_rental").product_id, self.bike
        )

    def test_rented_and_bought_of_one_product(self):
        """A bike that can be bought too: two lines, each at its own price."""
        self.bike.write({"sale_ok": True, "list_price": 400})
        self.buy(self.bike)
        self.rent()
        self.buy(self.bike)
        cart = self.cart()
        self.assertEqual(
            sorted(
                (line.pan_is_rental, line.product_uom_qty, line.price_unit)
                for line in cart.order_line
            ),
            [(False, 2, 400), (True, 1, 15)],
        )
        rented = cart.order_line.filtered("pan_is_rental")
        self.ask("/shop/cart/update", line_id=rented.id, quantity=0)
        cart = self.cart()
        self.assertFalse(cart.pan_is_rental)
        self.assertEqual(cart.amount_total, 800)

    def test_quantity_in_cart(self):
        self.rent()
        line = self.cart().order_line
        result = self.ask("/shop/cart/update", line_id=line.id, quantity=5)
        self.assertEqual(result["quantity"], 2)
        self.assertIn("Only 2", result["warning"])
        # Somebody else takes them: fewer is possible, and the cart says what is wrong.
        self.make_order(self.bike, 2, start=self.utc(10), days=1, confirm=True)
        result = self.ask("/shop/cart/update", line_id=line.id, quantity=1)
        self.assertEqual(result["quantity"], 1)
        self.assertFalse(result["cart_ready"])
        self.assertIn("o_pan_cart_problem", result["website_sale.cart_lines"])

    def test_change_period(self):
        """W03: prices follow; refused as a whole when not free."""
        self.rent(quantity=2)
        change = "/shop/rent/period"
        self.assertFalse(
            self.ask(change, start=self.at(10), stop=self.at(10, day=1))["problem"]
        )
        self.assertEqual(self.cart().amount_total, 40)
        self.make_order(self.bike, 1, start=self.utc(10, day=2), days=1, confirm=True)
        problem = self.ask(change, start=self.at(9, day=2), stop=self.at(12, day=2))[
            "problem"
        ]
        self.assertIn("Bike", problem)
        problem = self.ask(change, start=self.at(12), stop=self.at(9))["problem"]
        self.assertIn("after", problem)
        cart = self.cart()
        self.assertEqual(cart.pan_rental_stop, self.utc(10, day=1))
        self.assertEqual(cart.amount_total, 40)

    def test_last_bike(self):
        """W02: the second visitor hears it before paying."""
        self.bike.pan_rental_pieces = 1
        self.rent()
        first = self.cart()
        self.authenticate(None, None)
        self.opener.cookies.clear()
        self.authenticate(None, None)
        self.rent()
        second = self.cart()
        self.assertNotEqual(first, second)
        first._pan_hold()
        self.env.flush_all()
        self.assertFalse(second._is_cart_ready())
        with self.assertRaisesRegex(ValidationError, "Bike"):
            second._check_cart_is_ready_to_be_paid()
        with self.assertRaises(UserError):
            second._pan_hold()
        self.assertIn("o_pan_cart_problem", self.url_open("/shop/cart").text)
        self.assertTrue(self.url_open("/shop/checkout").url.endswith("/shop/cart"))

    def test_old_cart(self):
        """A cart of last week is not paid for a pick-up of last week."""
        self.rent()
        cart = self.cart()
        now = fields.Datetime.now()
        cart.write(
            {
                "pan_rental_start": now - timedelta(days=2),
                "pan_rental_stop": now - timedelta(days=1),
            }
        )
        with self.assertRaisesRegex(ValidationError, "past"):
            cart._check_cart_is_ready_to_be_paid()

    def test_merge(self):
        """Two carts of one visitor, each with a period: the cart of now decides, nothing becomes a sale."""
        self.bike.write({"sale_ok": True, "list_price": 400})
        self.rent(10, 15)
        old = self.cart()
        new = old.copy(
            {"pan_rental_start": self.utc(10), "pan_rental_stop": self.utc(11)}
        )
        new.website_id = self.website
        old.order_line.write({"order_id": new.id})
        self.assertEqual(new.order_line.mapped("pan_is_rental"), [True, True])
        self.assertEqual(new.order_line.mapped("price_unit"), [5, 5])
        empty = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "website_id": self.website.id,
                "company_id": self.company.id,
                "order_line": [(0, 0, {"product_id": self.bike.id})],
            }
        )
        new.order_line.write({"order_id": empty.id})
        self.assertEqual(empty.pan_rental_stop, self.utc(11))
        self.assertEqual(sorted(empty.order_line.mapped("price_unit")), [5, 5, 400])

    def test_proposed_period(self):
        """What the page starts with can be rented."""
        self.company.write(
            {f"pan_closed_{day}": True for day in ("mon", "tue", "wed", "sat", "sun")}
        )
        start, stop = self.company._pan_propose_web_period(1)
        self.assertFalse(self.company._pan_check_web_period(start, stop))
        self.assertIn(start.weekday(), (3, 4))
        start, stop = self.company._pan_propose_web_period(24)
        self.assertFalse(self.company._pan_check_web_period(start, stop))

    def test_cart_is_not_an_order(self):
        """What somebody is still choosing is not among the rental orders."""
        self.rent()
        cart = self.cart()
        action = self.env.ref("pan_rental.order_action")
        domain = [*safe_eval(action.domain), ("id", "=", cart.id)]
        self.assertTrue(cart.pan_is_cart)
        self.assertFalse(self.env["sale.order"].search(domain))
        cart.state = "sent"
        self.assertTrue(self.env["sale.order"].search(domain))

    def test_day_price_beside_hour(self):
        for page in (self.bike.website_url, "/shop?search=Bike"):
            text = html.fromstring(self.url_open(page).text).text_content()
            self.assertRegex(
                " ".join(text.split()), r"5.00[^/]* / Hour · .*20.00[^/]* / Day"
            )
        self.bike.pan_rental_price_ids[0].unlink()
        self.assertNotIn("/ Hour", self.url_open(self.bike.website_url).text)

    def test_period_on_a_phone(self):
        """The summary is closed there, so the period stands above its button."""
        self.rent()
        page = html.fromstring(self.url_open("/shop/address").text)
        period = page.xpath("//div[contains(@class, 'o_pan_order_period')]")[0]
        self.assertIn(self.cart()._pan_format_period()[0], period.text_content())
