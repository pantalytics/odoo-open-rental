# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import WebRentalCase


@tagged("post_install", "-at_install")
class TestWebFixedPrice(WebRentalCase):
    def test_a_fixed_price_in_the_shop(self):
        """No "/ Fixed Price" behind it, a day is proposed, and longer costs the same."""
        fixed = self.env.ref("pan_rental.period_fixed")
        tent = self.make_product("Tentje", {fixed: 60}, website_published=True)
        for url in ("/shop?search=Tentje", tent.website_url):
            page = self.url_open(url)
            self.assertEqual(page.status_code, 200)
            self.assertIn("60.00", page.text)
            self.assertNotIn("Fixed Price", page.text)
        self.rent(10, 13, product=tent)
        self.assertEqual(self.cart().order_line.price_unit, 60)

    def test_the_day_price_comes_first(self):
        """The fixed price beside it is the most a rental costs, not what it starts at."""
        fixed = self.env.ref("pan_rental.period_fixed")
        tent = self.make_product("Tentje", {fixed: 60, self.day: 20})
        price = tent.product_tmpl_id._pan_get_shortest_price(
            self.env["product.pricelist"]
        )
        self.assertEqual(price.period_id, self.day)
