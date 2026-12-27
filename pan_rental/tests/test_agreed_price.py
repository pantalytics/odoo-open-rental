# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta

from odoo.tests import Form, tagged

from .common import DAY, RentalCase

HOUR = timedelta(hours=1)


@tagged("post_install", "-at_install")
class TestAgreedPrice(RentalCase):
    """Orders from when a night too many was counted: 10:00 to 11:00 the next day was 3 nights."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tent = cls.make_product("Tent", {cls.night: 90}, pieces=20)

    def make_old(self, quantity=2):
        order = self.make_order(
            self.tent,
            quantity,
            start=datetime(2031, 1, 14, 9),
            pan_rental_stop=datetime(2031, 1, 15, 10),
            confirm=True,
        )
        line = order.order_line
        line.with_context(sale_write_from_compute=True).write(
            {"price_unit": 270, "technical_price_unit": 270}
        )
        self.assertEqual(order.amount_total, 270 * quantity)
        return order

    def test_every_night_after_the_invoice_is_charged(self):
        order = self.make_old()
        self.invoice(order)
        for nights in (1, 2, 3):
            order.pan_rental_stop += DAY
            self.assertEqual(order.amount_total, 540 + nights * 180)
        self.assertNotIn(
            "did not change its price", str(order.message_ids.mapped("body"))
        )
        order.pan_rental_stop -= 3 * DAY
        self.assertEqual(order.amount_total, 540)

    def test_a_dearer_price_is_for_the_extra_days_only(self):
        order = self.make_order(self.drill, days=1, confirm=True)
        self.invoice(order)
        self.drill.product_tmpl_id.pan_rental_price_ids[0].price = 12
        order.pan_rental_stop += DAY
        self.assertEqual(order.amount_total, 10 + 12)

    def test_another_number(self):
        order = self.make_old()
        order.order_line.product_uom_qty = 3
        self.assertEqual(order.amount_total, 810)
        with Form(order) as form:
            with form.order_line.edit(0) as line:
                line.product_uom_qty = 4
                self.assertEqual(line.price_unit, 270)
        self.assertEqual(order.amount_total, 1080)

    def test_another_period(self):
        order = self.make_old(1)
        order.pan_rental_stop += HOUR
        self.assertEqual(order.amount_total, 270)
        with Form(order) as form:
            form.pan_rental_stop = order.pan_rental_stop + DAY
            self.assertEqual(form.tax_totals["total_amount_currency"], 270)
        self.assertEqual(order.amount_total, 270)
        order.pan_rental_stop += 2 * DAY
        self.assertEqual(order.amount_total, 360)
        # Somebody makes it shorter: then it is what that costs.
        with Form(order) as form:
            form.pan_rental_stop = order.pan_rental_stop - 2 * DAY
            self.assertEqual(form.tax_totals["total_amount_currency"], 180)
        self.assertEqual(order.amount_total, 180)

    def test_period_and_number_at_once(self):
        order = self.make_old(1)
        with Form(order) as form:
            form.pan_rental_stop = order.pan_rental_stop + HOUR
            with form.order_line.edit(0) as line:
                line.product_uom_qty = 2
        self.assertEqual(order.amount_total, 540)
        order.write(
            {
                "pan_rental_stop": order.pan_rental_stop + HOUR,
                "order_line": [(1, order.order_line.id, {"price_unit": 100})],
            }
        )
        self.assertEqual(order.amount_total, 200)

    def test_a_quotation_is_worked_out_again(self):
        order = self.make_old(1)
        order._action_cancel()
        order.action_draft()
        order.order_line.product_uom_qty = 2
        self.assertEqual(order.amount_total, 180)

    def test_another_product(self):
        order = self.make_old(1)
        order.order_line.write({"product_id": self.drill.id, "product_uom_qty": 2})
        self.assertEqual(order.amount_total, 40)
