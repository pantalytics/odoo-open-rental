# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import RentalCase


@tagged("post_install", "-at_install")
class TestPrice(RentalCase):
    def price(self, product=None, days=1, **vals):
        return self.make_order(product, days=days, **vals).order_line.price_unit

    def test_cheapest_in_whole_periods(self):
        self.assertEqual(self.price(days=3), 30)
        self.assertEqual(self.price(days=6), 50)
        self.assertEqual(self.price(days=9), 90)
        order = self.make_order(days=6)
        self.assertEqual(order.order_line.pan_rental_price_text, "1 × Week")

    def test_quantity_times_price(self):
        order = self.make_order(quantity=2, days=3)
        self.assertEqual(order.amount_untaxed, 60)

    def test_bike_by_the_hour(self):
        bike = self.make_product("Bike", {self.hour: 5, self.half_day: 12})
        order = self.make_order(bike, days=3 / 24)
        self.assertEqual(order.order_line.price_unit, 12)
        self.assertEqual(order.order_line.pan_rental_price_text, "1 × 4 Hours")
        self.assertEqual(self.price(bike, days=2 / 24), 10)

    def test_night(self):
        hut = self.make_product("Hut", {self.night: 40})
        start = self.start.replace(hour=15)
        self.assertEqual(self.price(hut, start=start, days=1.75), 80)

    def test_pricelist_goes_first_and_falls_back(self):
        regular = self.env["product.pricelist"].create(
            {"name": "Regular", "currency_id": self.company.currency_id.id}
        )
        self.env["pan.rental.price"].create(
            {
                "product_tmpl_id": self.drill.product_tmpl_id.id,
                "period_id": self.day.id,
                "pricelist_id": regular.id,
                # Dearer than the general one: it still goes first.
                "price": 12,
            }
        )
        self.assertEqual(self.price(days=1, pricelist_id=regular.id), 12)
        self.assertEqual(self.price(days=1), 10)
        self.assertEqual(self.price(self.chair, days=1, pricelist_id=regular.id), 1)

    def test_a_discount_on_sales_does_not_touch_the_rental(self):
        self.env.user.group_ids |= self.env.ref("sale.group_discount_per_so_line")
        half = self.env["product.pricelist"].create(
            {
                "name": "Half",
                "currency_id": self.company.currency_id.id,
                "item_ids": [
                    (0, 0, {"compute_price": "percentage", "percent_price": 50})
                ],
            }
        )
        line = self.make_order(days=1, pricelist_id=half.id).order_line
        self.assertEqual((line.price_unit, line.discount), (10, 0))

    def test_variant_goes_first(self):
        size = self.env["product.attribute"].create(
            {
                "name": "Size",
                "value_ids": [(0, 0, {"name": "S"}), (0, 0, {"name": "L"})],
            }
        )
        tent = self.env["product.template"].create(
            {
                "name": "Tent",
                "pan_rent_ok": True,
                "taxes_id": False,
                "attribute_line_ids": [
                    (
                        0,
                        0,
                        {
                            "attribute_id": size.id,
                            "value_ids": [(6, 0, size.value_ids.ids)],
                        },
                    )
                ],
                "pan_rental_price_ids": [
                    (0, 0, {"period_id": self.day.id, "price": 20})
                ],
            }
        )
        small, large = tent.product_variant_ids
        self.env["pan.rental.price"].create(
            {
                "product_tmpl_id": tent.id,
                "product_ids": [(6, 0, large.ids)],
                "period_id": self.day.id,
                "price": 35,
            }
        )
        self.assertEqual(self.price(small), 20)
        self.assertEqual(self.price(large), 35)

    def test_other_currency(self):
        dollar = self.env.ref("base.USD")
        dollar.active = True
        self.drill.company_id = self.company
        self.env["res.currency.rate"].create(
            {
                "currency_id": dollar.id,
                "company_id": self.company.id,
                "name": "2020-01-01",
                "rate": 2.0,
            }
        )
        dollars = self.env["product.pricelist"].create(
            {"name": "Dollars", "currency_id": dollar.id}
        )
        self.assertEqual(self.price(days=1, pricelist_id=dollars.id), 20)

    def test_by_the_dozen(self):
        dozen = self.env.ref("uom.product_uom_dozen")
        order = self.make_order(self.chair, days=2)
        order.order_line.product_uom_id = dozen
        self.assertEqual(order.order_line.price_unit, 24)

    def test_tax_included_for_who_pays_none(self):
        group = self.env["account.tax.group"].create(
            {"name": "Group", "company_id": self.company.id}
        )
        tax = self.env["account.tax"].create(
            {
                "tax_group_id": group.id,
                "name": "25% in",
                "amount": 25,
                "price_include_override": "tax_included",
                "company_id": self.company.id,
                "country_id": self.company.account_fiscal_country_id.id,
            }
        )
        self.drill.taxes_id = tax
        free = self.env["account.fiscal.position"].create(
            {"name": "None", "company_id": self.company.id}
        )
        none = self.env["account.tax"].create(
            {
                "tax_group_id": group.id,
                "name": "0%",
                "amount": 0,
                "company_id": self.company.id,
                "country_id": self.company.account_fiscal_country_id.id,
                "original_tax_ids": [(6, 0, tax.ids)],
                "fiscal_position_ids": [(6, 0, free.ids)],
            }
        )
        order = self.make_order(days=1, fiscal_position_id=free.id)
        self.assertEqual(order.order_line.tax_ids, none)
        self.assertEqual(order.amount_total, 8)

    def test_typed_price_stays(self):
        order = self.make_order(days=3)
        with Form(order) as form:
            with form.order_line.edit(0) as line:
                line.price_unit = 25
        with Form(order) as form:
            form.pan_rental_stop = self.start + timedelta(days=6)
            self.assertTrue(form.show_update_pricelist)
        self.assertEqual(order.order_line.price_unit, 25)
        order.action_update_prices()
        self.assertEqual(order.order_line.price_unit, 50)

    def test_price_given_by_another_app_stays(self):
        order = self.make_order(days=3)
        order.order_line = [
            (0, 0, {"product_id": self.chair.id, "price_unit": 0.5}),
        ]
        order.pan_rental_stop += timedelta(days=1)
        self.assertEqual(order.order_line.mapped("price_unit"), [40, 0.5])

    def test_old_screen_does_not_set_the_price(self):
        """A screen opened before the period changed saves a line with the price it worked out then."""
        order = self.make_order(days=3)
        stale = {"product_uom_qty": 2, "price_unit": 30.0, "technical_price_unit": 30.0}
        order.pan_rental_stop = self.start + timedelta(days=6)
        order.write({"order_line": [(1, order.order_line.id, stale)]})
        self.assertEqual(order.order_line.price_unit, 50)
        self.assertEqual(order.amount_untaxed, 100)

    def test_no_price_is_not_free_of_charge(self):
        saw = self.make_product("Saw", {})
        order = self.make_order(saw)
        self.assertIn("Saw", order.pan_rental_warning)
        with self.assertRaisesRegex(UserError, "Saw"), self.env.cr.savepoint():
            order.action_confirm()
        order.order_line.price_unit = 7
        order.action_confirm()
        # A price of 0 is a price.
        case = self.make_product("Case", {self.day: 0})
        self.make_order(case, confirm=True)
