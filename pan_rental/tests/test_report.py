# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import RentalCase


@tagged("post_install", "-at_install")
class TestReport(RentalCase):
    def rows(self, order):
        self.env.flush_all()
        return self.env["pan.rental.report"].search([("order_id", "=", order.id)])

    def test_per_day(self):
        # From 10:00 to 9:00 is on four days of the calendar.
        order = self.make_order(quantity=2, days=3 - 1 / 24, confirm=True)
        rows = self.rows(order)
        self.assertEqual(len(rows), 4)
        self.assertAlmostEqual(sum(rows.mapped("price")), order.amount_untaxed)
        self.assertEqual(sum(rows.mapped("quantity")), 8)
        self.assertEqual(len(set(rows.ids)), 4)
        self.assertEqual(str(min(rows.mapped("date"))), "2031-01-14")

    def test_costs_on_the_product(self):
        order = self.make_order(confirm=True)
        order._create_invoices().action_post()
        order.pan_rental_stop = self.start.replace(day=20)
        rows = self.rows(order)
        self.assertEqual(rows.product_id, self.drill)
        self.assertAlmostEqual(sum(rows.mapped("price")), 50)

    def test_dozens(self):
        order = self.make_order(self.chair, 2, days=0.5)
        order.order_line.product_uom_id = self.env.ref("uom.product_uom_dozen")
        self.assertEqual(self.rows(order).quantity, 24)
