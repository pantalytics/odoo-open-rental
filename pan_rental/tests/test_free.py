# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from lxml import etree

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import DAY, RentalCase


@tagged("post_install", "-at_install")
class TestFree(RentalCase):
    def test_said_before_confirming(self):
        self.make_order(self.chair, 80, confirm=True)
        order = self.make_order(self.chair, 150)
        self.assertIn("150 asked, 120 free", order.pan_rental_warning)
        with self.assertRaisesRegex(UserError, "120 free"), self.env.cr.savepoint():
            order.action_confirm()
        order.order_line.product_uom_qty = 120
        self.assertFalse(order.pan_rental_warning)
        order.action_confirm()
        self.assertEqual(self.free(self.chair), 0)

    def test_quotation_and_cancelled_keep_nothing(self):
        self.make_order(self.chair, 80)
        self.make_order(self.chair, 80, confirm=True).action_cancel()
        self.assertEqual(self.free(self.chair), 200)

    def test_most_at_one_moment(self):
        self.make_order(self.chair, 80, days=2, confirm=True)
        self.make_order(
            self.chair, 80, start=self.start + 2 * DAY, days=2, confirm=True
        )
        self.assertEqual(self.free(self.chair, days=4), 120)

    def test_after_each_other(self):
        self.make_order(self.drill, 2, days=1, confirm=True)
        self.make_order(self.drill, 2, start=self.start + DAY, days=1, confirm=True)

    def test_preparation(self):
        self.drill.pan_preparation_hours = 2
        self.make_order(self.drill, 2, days=1, confirm=True)
        hour = timedelta(hours=1)
        after = self.start + DAY
        self.assertEqual(self.free(self.drill, after + hour), 0)
        self.assertEqual(self.free(self.drill, after + 2 * hour), 2)
        # The other way round: it has to be ready for the one that is there already.
        self.assertEqual(self.free(self.drill, self.start - DAY, days=1), 0)
        self.assertEqual(self.free(self.drill, self.start - DAY, days=1 - 2 / 24), 2)

    def test_two_lines_of_the_same_product(self):
        order = self.make_order(self.drill, 1)
        order.order_line = [(0, 0, {"product_id": self.drill.id, "product_uom_qty": 2})]
        self.assertIn("3 asked, 2 free", order.pan_rental_warning)
        with self.assertRaises(UserError):
            order.action_confirm()

    def test_dozens(self):
        order = self.make_order(self.chair, 17)
        order.order_line.product_uom_id = self.env.ref("uom.product_uom_dozen")
        self.assertIn("204 asked, 200 free", order.pan_rental_warning)

    def test_unit_only_when_it_says_something(self):
        order = self.make_order(self.chair, 2, confirm=True)
        self.assertFalse(order.pan_has_other_unit)
        dozens = self.make_order(self.chair, 2)
        dozens.order_line.product_uom_id = self.env.ref("uom.product_uom_dozen")
        self.assertTrue(dozens.pan_has_other_unit)
        self.env.user.group_ids += self.env.ref("uom.group_uom")
        arch = etree.fromstring(
            order.get_view(self.env.ref("sale.view_order_form").id, "form")["arch"]
        )
        # Odoo adds one that nobody sees, for who may not see units.
        [column] = [
            column
            for column in arch.xpath(
                "//field[@name='order_line']/list/field[@name='product_uom_id']"
            )
            if column.get("column_invisible") not in ("1", "True")
        ]
        self.assertIn("not parent.pan_has_other_unit", column.get("column_invisible"))

    def test_not_counted(self):
        self.drill.pan_rental_pieces = 0
        self.make_order(self.drill, 50, confirm=True)

    def test_changes_after_confirming(self):
        self.make_order(self.drill, 2, start=self.start + 3 * DAY, confirm=True)
        order = self.make_order(self.drill, 1, days=3, confirm=True)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.pan_rental_stop = self.start + 4 * DAY
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.order_line.product_uom_qty = 3
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.order_line = [
                (0, 0, {"product_id": self.drill.id, "product_uom_qty": 2})
            ]
        self.env.invalidate_all()
        self.assertEqual(order.pan_rental_stop, self.start + 3 * DAY)
        self.assertEqual(order.order_line.product_uom_qty, 1)
        order.order_line.product_uom_qty = 2

    def test_late_is_away(self):
        order = self.make_order(self.drill, 2, confirm=True)
        self.make_past(order)
        self.hand_over(order, "pickup")
        now = fields.Datetime.now()
        self.assertEqual(self.free(self.drill, now, days=1), 0)
        self.assertEqual(self.free(self.drill, now + 2 * DAY, days=1), 2)
        walk_in = self.make_order(self.drill, 1, start=now, days=1)
        with self.assertRaises(UserError):
            walk_in.action_confirm()

    def test_less_of_what_is_short(self):
        self.drill.pan_rental_pieces = 3
        order = self.make_order(quantity=3, days=4, confirm=True)
        self.drill.pan_rental_pieces = 1
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.order_line.product_uom_qty = 4
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.pan_rental_stop += DAY
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.write(
                {
                    "pan_rental_start": self.start + 8 * DAY,
                    "pan_rental_stop": self.start + 9 * DAY,
                }
            )
        order.order_line.product_uom_qty = 2
        order.pan_rental_stop -= DAY
        order.write({"note": "Call first"})
        self.assertTrue(order.pan_is_short)
        with self.assertRaises(UserError):
            order.order_line.product_uom_qty = 3

    def test_from_one_line_to_the_other(self):
        """Two lines of one product in one save: the total counts, not every step."""
        order = self.make_order(quantity=1)
        order.order_line.copy({"order_id": order.id})
        order.action_confirm()
        first, second = order.order_line
        order.write(
            {
                "order_line": [
                    (1, first.id, {"product_uom_qty": 2}),
                    (1, second.id, {"product_uom_qty": 0}),
                ]
            }
        )
        self.assertEqual(order.order_line.mapped("product_uom_qty"), [2, 0])
        with self.assertRaises(UserError):
            order.write({"order_line": [(1, second.id, {"product_uom_qty": 1})]})

    def test_shorter_and_more_in_one_save(self):
        order = self.make_order(quantity=1, days=4, confirm=True)
        self.make_order(quantity=1, start=self.start + 3 * DAY, days=2, confirm=True)
        order.write(
            {
                "order_line": [(1, order.order_line.id, {"product_uom_qty": 2})],
                "pan_rental_stop": self.start + 3 * DAY,
            }
        )
        with self.assertRaises(UserError):
            order.pan_rental_stop = self.start + 4 * DAY

    def test_taken_along_before_its_period(self):
        """Gone since now, for a period next week: not free in the days before it."""
        order = self.make_order(self.drill, 1, confirm=True)
        now = fields.Datetime.now()
        order.write(
            {"pan_rental_start": now + 5 * DAY, "pan_rental_stop": now + 6 * DAY}
        )
        self.assertEqual(self.free(self.drill, now + DAY, days=1), 2)
        self.hand_over(order, "pickup")
        self.assertEqual(self.free(self.drill, now + DAY, days=1), 1)
        with self.assertRaises(UserError):
            self.make_order(self.drill, 2, start=now + DAY, days=1, confirm=True)

    def test_back_early_is_free_early(self):
        order = self.make_order(self.drill, 2, confirm=True)
        now = fields.Datetime.now()
        order.write({"pan_rental_start": now - DAY, "pan_rental_stop": now + 5 * DAY})
        self.hand_over(order, "pickup")
        self.assertEqual(self.free(self.drill, now, days=2), 0)
        self.hand_over(order, "return", 1)
        self.assertEqual(self.free(self.drill, now, days=2), 1)

    def test_not_collected_is_free_after_its_period(self):
        order = self.make_order(self.drill, 2, confirm=True)
        self.make_past(order)
        self.assertEqual(self.free(self.drill, fields.Datetime.now(), days=1), 2)

    def test_short(self):
        order = self.make_order(self.drill, 2, confirm=True)
        self.assertFalse(order.pan_is_short)
        self.drill.pan_rental_pieces = 1
        self.env.invalidate_all()
        self.assertTrue(order.pan_is_short)
        self.assertIn("2 asked, 1 free", order.pan_rental_warning)
        orders = self.env["sale.order"]
        self.assertIn(order, orders.search([("pan_is_short", "=", True)]))
        self.assertNotIn(order, orders.search([("pan_is_short", "=", False)]))

    def test_own_company_only(self):
        other = self.env["res.company"].create({"name": "Other"})
        self.assertEqual(self.drill.with_company(other).pan_rental_pieces, 0)
        self.make_order(self.drill, 2, confirm=True)
        self.drill.with_company(other).pan_rental_pieces = 5
        free = self.drill._pan_get_free(self.start, self.start + DAY, other)
        self.assertEqual(free[self.drill], 5)

    def test_colleagues_orders_count(self):
        self.make_order(self.drill, 2, confirm=True, user_id=self.env.user.id)
        colleague = self.salesman("own")
        order = self.make_order(self.drill, 1, user_id=colleague.id).with_user(
            colleague
        )
        self.assertIn("0 free", order.pan_rental_warning)
        with self.assertRaises(UserError):
            order.action_confirm()

    def test_many_orders_stay_quick(self):
        """One search for all orders on the screen, however many there are."""
        orders = self.env["sale.order"]
        for number in range(3):
            orders |= self.make_order(self.chair, 1, start=self.start + number * DAY)
        self.env.invalidate_all()
        orders.mapped("pan_rental_warning")
        self.env.invalidate_all()
        with self.assertQueryCount(__system__=60):
            few = orders[:1]
            few.mapped("pan_rental_warning")
        counts = []
        for batch in (orders[:1], orders):
            self.env.invalidate_all()
            before = self.env.cr.sql_log_count
            batch.mapped("pan_rental_warning")
            counts.append(self.env.cr.sql_log_count - before)
        self.assertLessEqual(counts[1], counts[0] + 2)

    def test_short_filter_on_random_orders(self):
        products = [
            self.make_product(
                f"P{n}", {self.day: 1}, pieces=6, pan_preparation_hours=n * 3
            )
            for n in range(4)
        ]
        found = [0, 0]
        for seed in range(4):
            orders = self.random_orders(products, 25, seed)
            for product in products[seed % 2 :: 2]:
                product.pan_rental_pieces = 3
            found = [a + b for a, b in zip(found, self.check_short(orders))]
            for product in products:
                product.pan_rental_pieces = 6 * (seed + 2)
        self.assertGreater(min(found), 5, found)
