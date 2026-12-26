# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields
from odoo.addons.pan_rental.tests.common import DAY, RentalCase
from odoo.exceptions import UserError
from odoo.tests import Form, tagged


@tagged("post_install", "-at_install")
class TestSchedule(RentalCase):
    def load(self, group="pan_schedule_product_id", domain=()):
        return self.env["sale.order.line"].pan_gantt_load(
            [("pan_is_rental", "=", True), *domain],
            ["pan_schedule_color", "pan_schedule_warning", "order_id"],
            "pan_rental_start",
            "pan_rental_stop",
            [group],
            {
                "start": "2031-01-12 23:00:00",
                "stop": "2031-01-19 23:00:00",
                "first_day": "2031-01-13",
                "last_day": "2031-01-19",
            },
        )

    def test_rows_also_when_free(self):
        order = self.make_order(self.drill, confirm=True)
        data = self.load()
        rows = [row["id"] for row in data["rows"]]
        self.assertIn(self.drill.id, rows)
        self.assertIn(self.chair.id, rows)
        self.assertNotIn(self.napkin.id, rows)
        self.assertEqual(
            [record["id"] for record in data["records"]], order.order_line.ids
        )
        self.assertEqual(data["info"][self.drill.id]["note"], "2 pieces")

    def test_one_product_when_looking_for_it(self):
        self.make_order(self.drill)
        data = self.load(domain=[("product_id", "ilike", "drill")])
        self.assertEqual([row["id"] for row in data["rows"]], [self.drill.id])

    def test_drag(self):
        order = self.make_order(self.drill, 2, confirm=True)
        line = order.order_line
        line.write(
            {
                "pan_rental_start": self.start + 7 * DAY,
                "pan_rental_stop": self.start + 14 * DAY,
            }
        )
        self.assertEqual(order.pan_rental_start, self.start + 7 * DAY)
        self.assertEqual(line.price_unit, 50)
        self.make_order(self.drill, 1, confirm=True)
        with self.assertRaises(UserError):
            line.write(
                {
                    "pan_rental_start": self.start,
                    "pan_rental_stop": self.start + 7 * DAY,
                }
            )

    def test_draw_a_new_one(self):
        form = Form(
            self.env["sale.order.line"].with_context(
                default_pan_schedule_product_id=self.drill.id,
                default_product_id=self.drill.id,
                default_pan_rental_start=self.start,
                default_pan_rental_stop=self.start + 6 * DAY,
            ),
            "pan_rental_schedule.schedule_form",
        )
        self.assertEqual(form.pan_schedule_free, "2")
        form.pan_schedule_partner_id = self.partner
        form.product_uom_qty = 2
        self.assertIn("100.00", form.pan_schedule_price)
        line = form.save()
        self.assertEqual(line.order_id.partner_id, self.partner)
        self.assertTrue(line.order_id.pan_is_rental)
        self.assertEqual(line.order_id.pan_rental_stop, self.start + 6 * DAY)
        self.assertEqual((line.price_unit, line.product_uom_qty), (50, 2))
        self.assertEqual(line.order_id.state, "draft")

    def test_search_a_free_product(self):
        """Somebody who looks for the drill sees its row, also in a week without rentals."""
        start = fields.Datetime.to_string(self.start)
        for value in ("Drill", self.drill.id):
            rows = self.env["sale.order.line"]._pan_gantt_rows(
                "pan_schedule_product_id",
                [
                    ("product_id", "ilike" if value == "Drill" else "=", value),
                    ("state", "!=", "cancel"),
                ],
                start,
                start,
            )
            self.assertIn(self.drill.id, [row["id"] for row in rows])
            self.assertNotIn(self.chair.id, [row["id"] for row in rows])

    def test_the_row_fills_in_the_product(self):
        """The view gives the field of the row, which is not the product itself."""
        line = self.env["sale.order.line"].with_context(
            default_pan_schedule_product_id=self.drill.id
        )
        form = Form(line, "pan_rental_schedule.schedule_form")
        self.assertEqual(form.product_id, self.drill)

    def test_change_in_the_dialog(self):
        order = self.make_order(self.drill, confirm=True)
        with Form(order.order_line, "pan_rental_schedule.schedule_form") as form:
            form.pan_rental_stop = self.start + 6 * DAY
        self.assertEqual(order.pan_rental_stop, self.start + 6 * DAY)
        self.assertEqual(order.pan_rental_start, self.start)
        self.assertEqual(order.amount_untaxed, 50)

    def test_copy_is_a_new_order(self):
        order = self.make_order(self.drill, confirm=True)
        copied = order.order_line.copy(
            {
                "pan_rental_start": self.start + 7 * DAY,
                "pan_rental_stop": self.start + 8 * DAY,
            }
        )
        self.assertNotEqual(copied.order_id, order)
        self.assertEqual(order.pan_rental_start, self.start)
        self.assertEqual(copied.price_unit, 10)
        self.assertEqual(copied.order_id.state, "draft")

    def test_colours_and_warning(self):
        order = self.make_order(self.drill, confirm=True)
        line = order.order_line
        self.assertEqual(
            (line.pan_schedule_color, line.pan_schedule_warning), (4, False)
        )
        self.make_past(order)
        self.hand_over(order, "pickup")
        self.assertEqual(
            (line.pan_schedule_color, line.pan_schedule_warning), (1, True)
        )

    def test_every_product_quickly(self):
        for number in range(12):
            self.make_order(self.chair, 1, start=self.start + (number % 5) * DAY)
        self.env.invalidate_all()
        self.load()
        before = self.env.cr.sql_log_count
        self.env.invalidate_all()
        self.load()
        self.assertLess(self.env.cr.sql_log_count - before, 60)
