# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json

from lxml import html

from odoo.tests import tagged

from .common import WebRentalCase


@tagged("post_install", "-at_install")
class TestWebPrice(WebRentalCase):
    """Something that is only rented has a sales price of 1.00, and no visitor may see it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bike.write({"list_price": 1, "compare_list_price": 3})

    def setUp(self):
        super().setUp()
        self.authenticate(None, None)

    def markup(self, product):
        page = html.fromstring(self.url_open(product.website_url).text)
        for script in page.xpath("//script[@type='application/ld+json']"):
            data = json.loads(script.text)
            for item in data if isinstance(data, list) else [data]:
                if item.get("name") == product.name:
                    return item
        return {}

    def test_structured_data(self):
        offers = self.markup(self.bike)["offers"]
        self.assertEqual(offers["price"], 5)
        self.assertIn("LeaseOut", offers["businessFunction"])
        quantity = offers["priceSpecification"]["referenceQuantity"]
        self.assertEqual((quantity["value"], quantity["unitCode"]), (1, "HUR"))
        self.bike.pan_rental_price_ids.unlink()
        self.assertNotIn("offers", self.markup(self.bike))

    def test_info(self):
        """Every other place of the shop reads this one."""
        info = self.ask(
            "/website_sale/get_combination_info",
            product_template_id=self.bike.product_tmpl_id.id,
            product_id=self.bike.id,
            combination=[],
            add_qty=1,
        )
        self.assertEqual((info["price"], info["list_price"]), (5, 5))
        self.assertFalse(info["compare_list_price"])
        self.assertFalse(info["has_discounted_price"])
        self.assertEqual(info["pan_rental_period"], "Hour")

    def test_search(self):
        """The list that opens under the search box."""
        result = self.ask(
            "/website/snippet/autocomplete",
            search_type="products",
            term="Bike",
            order="name asc",
            limit=5,
            options={
                "displayImage": False,
                "displayDescription": False,
                "displayExtraLink": False,
                "displayDetail": True,
            },
        )
        text = json.dumps(result)
        self.assertIn("5.00", text)
        self.assertIn("/ Hour", text)
        self.assertNotIn("1.00", text)

    def test_no_price(self):
        """Not for free: contact us."""
        self.bike.pan_rental_price_ids.unlink()
        page = html.fromstring(self.url_open("/shop?search=Bike").text)
        [card] = page.xpath("//form[contains(@class, 'oe_product_cart')]")
        self.assertNotIn("1.00", card.text_content())
        page = self.url_open(self.bike.website_url)
        self.assertEqual(page.status_code, 200)
        main = html.fromstring(page.text).xpath("//div[@id='product_details']")[0]
        self.assertNotIn("1.00", main.text_content())

    def test_rented_and_sold(self):
        """The sales price first, what renting costs below it."""
        self.bike.write({"sale_ok": True, "list_price": 400, "compare_list_price": 0})
        page = html.fromstring(self.url_open("/shop?search=Bike").text)
        text = " ".join(page.text_content().split())
        self.assertRegex(text, r"400.00.* Rent: \D*5.00[^/]* / Hour")

    def test_feed(self):
        """A price per hour is no price in a list of goods for sale."""
        domain = self.website._get_basic_feed_product_domain()
        products = self.env["product.product"].search(domain)
        self.assertNotIn(self.bike, products)
        self.assertIn(self.helmet, products)
