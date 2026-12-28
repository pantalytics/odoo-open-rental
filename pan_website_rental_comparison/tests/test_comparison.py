# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from lxml import html

from odoo.addons.pan_website_rental.tests.common import WebRentalCase
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestComparison(WebRentalCase):
    def setUp(self):
        super().setUp()
        self.bike.list_price = 1
        self.authenticate(None, None)

    def test_page(self):
        """W17: the price with its period and a way to the product, beside something that is sold."""
        products = f"{self.bike.id},{self.helmet.id}"
        page = html.fromstring(self.url_open(f"/shop/compare?products={products}").text)
        text = " ".join(page.text_content().split())
        self.assertRegex(text, r"5.00[^/]* / Hour")
        self.assertRegex(text, r"30.00")
        self.assertNotRegex(text, r"\D1.00")
        self.assertEqual(
            page.xpath("//a[contains(@class, 'o_pan_compare_rent')]/@href"),
            [self.bike.website_url],
        )
        bought = page.xpath(
            "//button[@name='comparison_add_to_cart']/@data-product-product-id"
        )
        self.assertEqual(bought, [str(self.helmet.id)])

    def test_bar(self):
        """The bar at the bottom of the shop."""
        rows = self.ask(
            "/shop/compare/get_product_data",
            product_ids=[self.bike.id, self.helmet.id],
        )
        got = {row["id"]: (row["price"], row.get("pan_rental_period")) for row in rows}
        self.assertEqual(got, {self.bike.id: (5, "Hour"), self.helmet.id: (30, None)})
