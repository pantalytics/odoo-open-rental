# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_website_rental.tests.common import WebRentalCase
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestWebsiteRentalStock(WebRentalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.scooter = cls.make_product(
            "Scooter",
            {cls.hour: 5, cls.day: 20},
            is_storable=True,
            website_published=True,
            allow_out_of_stock_order=False,
        )
        cls.env["stock.quant"]._update_available_quantity(
            cls.scooter, cls.warehouse.lot_stock_id, 2
        )

    def setUp(self):
        super().setUp()
        self.authenticate(None, None)

    def test_all_away_today(self):
        """Everything is at customers this week: still for rent in June."""
        order = self.make_order(self.scooter, 2, start=self.utc(10, day=-7), days=1)
        order.action_confirm()
        self.hand_over(order, "pickup")
        self.assertEqual(self.scooter.free_qty, 0)
        self.assertFalse(self.offer(product=self.scooter)["problem"])
        self.rent(product=self.scooter, quantity=2)
        cart = self.cart()
        self.assertTrue(cart._is_cart_ready())
        self.assertTrue(cart._all_product_available())
        self.assertTrue(cart.order_line._check_availability())
        page = self.url_open(self.scooter.website_url).text
        self.assertIn("o_pan_rent_add", page)

    def test_quantity(self):
        self.rent(product=self.scooter)
        line = self.cart().order_line
        result = self.ask("/shop/cart/update", line_id=line.id, quantity=5)
        self.assertEqual(result["quantity"], 2)

    def test_sold_beside_rented(self):
        """What is rented does not count as stock taken for the ones that are bought."""
        self.scooter.write({"sale_ok": True, "list_price": 900})
        self.rent(product=self.scooter, quantity=2)
        self.buy(self.scooter)
        cart = self.cart()
        sold = cart.order_line.filtered(lambda line: not line.pan_is_rental)
        self.assertEqual((sold.product_uom_qty, sold.price_unit), (1, 900))
        self.assertTrue(sold._check_availability())
