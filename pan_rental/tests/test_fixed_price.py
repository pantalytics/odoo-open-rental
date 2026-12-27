# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import Form, tagged

from .common import RentalCase


@tagged("post_install", "-at_install")
class TestFixedPrice(RentalCase):
    """A price that does not grow with the days, and prices on the form of a pricelist."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fixed = cls.env.ref("pan_rental.period_fixed")
        cls.pricelist = cls.env["product.pricelist"].create(
            {"name": "Regular", "currency_id": cls.company.currency_id.id}
        )

    def test_same_price_whatever_the_length(self):
        insurance = self.make_product("Insurance", {self.fixed: 15}, type="service")
        for days in (1 / 24, 1, 40, 400):
            line = self.make_order(insurance, 2, days=days).order_line
            self.assertEqual((line.price_unit, line.price_subtotal), (15, 30))
            self.assertEqual(line.pan_rental_price_text, "Fixed Price")

    def test_the_most_a_rental_costs(self):
        """Beside a price per day the cheapest wins, as always."""
        van = self.make_product("Van", {self.day: 40, self.fixed: 100})
        prices = [
            self.make_order(van, days=days).order_line.price_unit for days in (1, 2, 3)
        ]
        self.assertEqual(prices, [40, 80, 100])
        text = van.product_tmpl_id.pan_rental_price_text
        self.assertIn("(Fixed Price)", text)
        self.assertLess(text.index("Day"), text.index("Fixed Price"))

    def test_a_tie_shows_the_fixed_price_or_the_one_period(self):
        van = self.make_product("Van", {self.day: 50, self.fixed: 100})
        line = self.make_order(van, days=2).order_line
        self.assertEqual(line.pan_rental_price_text, "Fixed Price")

    def test_by_the_night_with_duration_0(self):
        self.fixed.write({"overnight": True, "unit": "day"})
        hut = self.make_product("Hut", {self.fixed: 60})
        self.assertEqual(self.make_order(hut, days=5).order_line.price_unit, 60)

    def test_longer_after_the_invoice_costs_nothing(self):
        van = self.make_product("Van", {self.fixed: 100}, pan_late_price_day=25)
        order = self.make_order(van, days=2, confirm=True)
        self.invoice(order)
        order.pan_rental_stop += timedelta(days=5)
        self.assertEqual(order.amount_untaxed, 100)
        self.assertFalse(order.order_line.pan_cost_ids)

    def test_longer_after_the_invoice_pays_up_to_the_fixed_price(self):
        van = self.make_product("Van", {self.day: 40, self.fixed: 100})
        order = self.make_order(van, days=1, confirm=True)
        self.invoice(order)
        order.pan_rental_stop += timedelta(days=5)
        self.assertEqual(order.amount_untaxed, 100)

    def test_late_still_costs_its_own_price(self):
        van = self.make_product("Van", {self.fixed: 100}, pan_late_price_day=25)
        order = self.make_order(van, confirm=True)
        self.hand_over(order, "pickup")
        self.env.cr.execute(
            "UPDATE sale_order SET pan_rental_start = now() at time zone 'UTC' - interval '4 days', "
            "pan_rental_stop = now() at time zone 'UTC' - interval '25 hours' WHERE id = %s",
            [order.id],
        )
        self.env.invalidate_all()
        self.hand_over(order, "return")
        self.assertEqual(order.amount_untaxed, 125)

    # --------------------------------------------------------------------------------- the form of a pricelist

    def test_prices_on_the_pricelist(self):
        self.env.user.group_ids |= self.env.ref("product.group_product_pricelist")
        with Form(self.pricelist) as form:
            with form.pan_rental_price_ids.new() as price:
                price.product_tmpl_id = self.drill.product_tmpl_id
                price.period_id = self.day
                price.price = 7
        order = self.make_order(days=2, pricelist_id=self.pricelist.id)
        self.assertEqual(order.order_line.price_unit, 14)
        self.assertEqual(self.make_order(days=2).order_line.price_unit, 20)
        # A copy of the pricelist rents out for the same.
        copy = self.pricelist.copy()
        order = self.make_order(days=2, pricelist_id=copy.id)
        self.assertEqual(order.order_line.price_unit, 14)

    def make_tent(self):
        size = self.env["product.attribute"].create(
            {
                "name": "Size",
                "value_ids": [
                    Command.create({"name": "S"}),
                    Command.create({"name": "L"}),
                ],
            }
        )
        return self.env["product.template"].create(
            {
                "name": "Tent",
                "pan_rent_ok": True,
                "taxes_id": False,
                "attribute_line_ids": [
                    Command.create(
                        {
                            "attribute_id": size.id,
                            "value_ids": [Command.set(size.value_ids.ids)],
                        }
                    )
                ],
            }
        )

    def test_another_product_drops_the_variants(self):
        self.env.user.group_ids |= self.env.ref("product.group_product_pricelist")
        self.env.user.group_ids |= self.env.ref("product.group_product_variant")
        tent = self.make_tent()
        with Form(self.pricelist) as form:
            with form.pan_rental_price_ids.new() as price:
                price.product_tmpl_id = tent
                price.product_ids.add(tent.product_variant_ids[1])
                price.period_id = self.day
                price.price = 7
                price.product_tmpl_id = self.drill.product_tmpl_id
                self.assertFalse(price.product_ids)

    def test_a_copy_keeps_the_price_of_a_variant(self):
        tent = self.make_tent()
        self.env["pan.rental.price"].create(
            [
                {
                    "product_tmpl_id": tent.id,
                    "product_ids": [Command.set(variant.ids)],
                    "period_id": self.day.id,
                    "price": price,
                }
                for variant, price in zip(tent.product_variant_ids, (20, 35))
            ]
        )
        copy = tent.copy()
        prices = [
            self.make_order(variant, days=1).order_line.price_unit
            for variant in copy.product_variant_ids
        ]
        self.assertEqual(prices, [20, 35])

    def test_a_salesperson_reads_and_does_not_write(self):
        seller = self.salesman("seller")
        pricelist = self.pricelist.with_user(seller)
        self.assertFalse(pricelist.pan_rental_price_ids)
        with self.assertRaises(AccessError):
            pricelist.write(
                {
                    "pan_rental_price_ids": [
                        Command.create(
                            {
                                "product_tmpl_id": self.drill.product_tmpl_id.id,
                                "period_id": self.day.id,
                                "price": 1,
                            }
                        )
                    ]
                }
            )

    def test_prices_of_another_company(self):
        """On a product that both sell, and the form of the product still opens and saves."""
        self.env.user.group_ids |= self.env.ref("product.group_product_pricelist")
        other = self.env["res.company"].create({"name": "Other"})
        shared = self.make_product("Shared", {self.day: 5}).product_tmpl_id
        self.assertFalse(shared.company_id)
        ours, theirs, everybody = self.env["product.pricelist"].create(
            [
                {
                    "name": name,
                    "company_id": company.id,
                    "pan_rental_price_ids": [
                        Command.create(
                            {
                                "product_tmpl_id": shared.id,
                                "period_id": self.day.id,
                                "price": price,
                            }
                        )
                    ],
                }
                for name, company, price in (
                    ("Ours", self.company, 4),
                    ("Theirs", other, 3),
                    ("Everybody", self.env["res.company"], 2),
                )
            ]
        )
        self.assertEqual(theirs.pan_rental_price_ids.price, 3)
        self.env.flush_all()
        self.env.invalidate_all()
        user = self.salesman(
            "prices", "sales_team.group_sale_manager,product.group_product_manager"
        )
        Price = self.env["pan.rental.price"].with_user(user)
        found = Price.search([("product_tmpl_id", "=", shared.id)])
        self.assertEqual(sorted(found.mapped("price")), [2, 4, 5])
        with self.assertRaises(AccessError):
            Price.browse(theirs.pan_rental_price_ids.id).read(["price"])
        with Form(shared.with_user(user)) as form:
            self.assertEqual(len(form.pan_rental_price_ids), 3)
            form.name = "Shared 2"
        self.assertEqual(len(shared.pan_rental_price_ids), 4)
        self.assertTrue(ours and everybody)
