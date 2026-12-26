# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re

from odoo.fields import Command
from odoo.tests import tagged

from .common import WebRentalCase


@tagged("post_install", "-at_install")
class TestWebDeposit(WebRentalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.pan_deposit_account_id = cls.env["account.account"].create(
            {
                "name": "Deposits of customers",
                "code": "299999",
                "account_type": "liability_current",
                "company_ids": [Command.set(cls.company.ids)],
            }
        )
        cls.bike.pan_deposit = 50

    def deposit(self):
        return self.cart().order_line.filtered(
            lambda line: line.pan_cost_kind == "deposit"
        )

    def totals(self):
        """The rows under the cart."""
        page = self.url_open("/shop/cart").text
        rows = {}
        for name in ("o_order_total_untaxed", "pan_deposit", "o_order_total"):
            row = re.search(rf'<tr[^>]*name="{name}".*?</tr>', page, re.S)
            text = re.sub(r"<[^>]+>", "", row[0]) if row else ""
            rows[name] = float("".join(re.findall(r"[\d.]", text)) or 0)
        return list(rows.values())

    def test_on_the_page(self):
        page = self.url_open(self.bike.website_url).text
        self.assertRegex(page, r"(?s)Deposit per piece:.{0,200}50\.00")
        self.bike.pan_deposit = 0
        self.assertNotIn("Deposit per piece", self.url_open(self.bike.website_url).text)

    def test_in_the_cart(self):
        """A row of the totals, not something in the cart."""
        self.rent()
        self.assertEqual(self.totals(), [15, 50, 65])
        self.rent()
        cart = self.cart()
        self.assertEqual(cart.cart_quantity, 2)
        self.assertEqual(cart.website_order_line.product_id, self.bike)
        self.assertEqual(self.totals(), [30, 100, 130])
        self.ask("/shop/rent/period", start=self.at(10), stop=self.at(11))
        self.assertEqual(self.totals(), [10, 100, 110])

    def test_cannot_be_changed(self):
        """Not by who sends the number of the line."""
        self.rent()
        deposit = self.deposit()
        for quantity in (0, 5):
            self.ask("/shop/cart/update", line_id=deposit.id, quantity=quantity)
            self.assertEqual(self.deposit().product_uom_qty, 1)
        rented = deposit.pan_cost_of_id
        self.ask("/shop/cart/update", line_id=rented.id, quantity=0)
        self.assertFalse(self.cart().order_line)

    def test_no_account(self):
        """The shop does not take money that it cannot book."""
        self.rent()
        self.assertFalse(self.cart()._pan_get_cart_problem())
        self.company.pan_deposit_account_id = False
        self.assertIn(
            "Bike cannot be rented online now", self.cart()._pan_get_cart_problem()
        )
        self.assertFalse(self.cart()._is_cart_ready())

    def test_delivery(self):
        """A deposit does not make a delivery free."""
        self.rent()
        self.assertEqual(self.cart()._compute_amount_total_without_delivery(), 15)

    def test_paid(self):
        """Paid with the order, and held as soon as it is invoiced."""
        self.rent()
        cart = self.cart()
        cart.partner_id = self.partner
        cart.action_confirm()
        cart._create_invoices().action_post()
        self.assertEqual(cart.amount_invoiced, 65)
        self.assertEqual(cart.pan_deposit_held, 0)
