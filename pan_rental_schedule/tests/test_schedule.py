# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.addons.pan_rental.tests.common import DAY, RentalCase
from odoo.exceptions import UserError
from odoo.tests import Form, tagged


@tagged("post_install", "-at_install")
class TestSchedule(RentalCase):
    def load(self, group="product_id", domain=()):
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
        self.assertEqual(data["info"][self.drill.id]["note"], "2 pieces, 1 free")

    def test_one_product_when_looking_for_it(self):
        self.make_order(self.drill)
        data = self.load(domain=[("product_id", "ilike", "drill")])
        self.assertEqual([row["id"] for row in data["rows"]], [self.drill.id])

    def drag(self, line, start=0, stop=0):
        """As the screen does: what it showed, and what it says after."""
        vals = {
            "pan_rental_start": line.pan_rental_start + start * DAY,
            "pan_rental_stop": line.pan_rental_stop + stop * DAY,
        }
        seen = {name: fields.Datetime.to_string(line[name]) for name in vals}
        return line.pan_gantt_write(
            {name: fields.Datetime.to_string(value) for name, value in vals.items()},
            seen,
        )

    def test_undo_a_drag(self):
        order = self.make_order(self.drill, 1, days=1, confirm=True)
        line = order.order_line
        self.assertEqual(line.price_unit, 10)
        answer = self.drag(line, stop=2)
        self.assertEqual((line.price_unit, order.amount_total), (30, 30))
        self.assertIn(order.name, answer["message"])
        self.assertIn("30.00", answer["message"])
        self.assertIn("10.00", answer["message"])
        self.assertEqual(answer["button"], "Undo")
        # The price list changed: Undo is what it was, not what it would be now.
        self.drill.product_tmpl_id.pan_rental_price_ids.price = 12
        getattr(line, answer["method"])(*answer["args"])
        self.assertEqual(order.pan_rental_start, self.start)
        self.assertEqual(order.pan_rental_stop, self.start + DAY)
        self.assertEqual((line.price_unit, line.technical_price_unit), (10, 10))
        # Once is enough.
        with self.assertRaises(UserError):
            line.pan_undo_move(*answer["args"])

    def test_undo_is_for_who_dragged(self):
        line = self.make_order(self.drill, confirm=True).order_line
        answer = self.drag(line, stop=1)
        seller = self.salesman("other", "sales_team.group_sale_salesman_all_leads")
        for user, token in ((seller, answer["args"][0]), (self.env.user, "bm8")):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                line.with_user(user).pan_undo_move(token)
        self.assertEqual(line.pan_rental_stop, self.start + 4 * DAY)

    def test_a_browser_cannot_say_what_it_was(self):
        line = self.make_order(self.drill, confirm=True).order_line
        line = line.with_context(
            pan_rental_before={"period": [], "total": 0, "lines": []}
        )
        self.assertFalse(line._pan_gantt_after({}))

    def test_no_bar_without_pieces(self):
        self.drill.pan_rental_pieces = 5
        with self.assertRaisesRegex(UserError, "how many"), self.env.cr.savepoint():
            self.draw(0)
        line = self.draw(2)
        dialog = line.with_context(pan_gantt_scale="week")
        with self.assertRaisesRegex(UserError, "how many"), self.env.cr.savepoint():
            dialog.product_uom_qty = 0
        # On the order it is how a line ends.
        line.product_uom_qty = 0

    def draw(self, quantity):
        with Form(
            self.env["sale.order.line"].with_context(
                default_product_id=self.drill.id,
                default_pan_rental_start=self.start,
                default_pan_rental_stop=self.start + DAY,
            ),
            "pan_rental_schedule.schedule_form",
        ) as form:
            form.pan_schedule_partner_id = self.partner
            form.product_uom_qty = quantity
        return form.record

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
                "product_id",
                [
                    ("product_id", "ilike" if value == "Drill" else "=", value),
                    ("state", "!=", "cancel"),
                ],
                start,
                start,
            )
            self.assertIn(self.drill.id, [row["id"] for row in rows])
            self.assertNotIn(self.chair.id, [row["id"] for row in rows])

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
        self.make_past(order, ago=timedelta(minutes=20))
        self.hand_over(order, "pickup")
        self.assertEqual(
            (line.pan_schedule_color, line.pan_schedule_warning), (2, False)
        )
        order = self.make_order(self.chair, confirm=True)
        line = order.order_line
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

    def seen(self, record):
        """What the timeline sends along with a drag."""
        return {
            "pan_rental_start": fields.Datetime.to_string(record["pan_rental_start"]),
            "pan_rental_stop": fields.Datetime.to_string(record["pan_rental_stop"]),
            "product_id": record["product_id"][0],
            "order_id": record["order_id"][0],
        }

    def read_bar(self, line, start, stop):
        records = self.env["sale.order.line"].pan_gantt_load(
            [("pan_is_rental", "=", True)],
            [
                "pan_rental_start",
                "pan_rental_stop",
                "product_id",
                "order_id",
                "pan_schedule_quantity",
                "pan_schedule_return",
            ],
            "pan_rental_start",
            "pan_rental_stop",
            ["product_id"],
            {
                "start": fields.Datetime.to_string(start),
                "stop": fields.Datetime.to_string(stop),
                "first_day": fields.Date.to_string(start),
                "last_day": fields.Date.to_string(stop),
            },
        )["records"]
        return next((record for record in records if record["id"] == line.id), None)

    def test_two_screens(self):
        """Two people have the schedule open. The second one to drag does not undo the first."""
        line = self.make_order(self.drill, confirm=True).order_line
        week = self.start - DAY, self.start + 6 * DAY
        first, second = self.read_bar(line, *week), self.read_bar(line, *week)
        line.pan_gantt_write(
            {"pan_rental_stop": self.start + 2 * DAY}, self.seen(first)
        )
        with self.assertRaisesRegex(UserError, "Somebody changed this"):
            line.pan_gantt_write(
                {
                    "pan_rental_start": self.start + 3 * DAY,
                    "pan_rental_stop": self.start + 4 * DAY,
                },
                self.seen(second),
            )
        self.assertEqual(line.order_id.pan_rental_stop, self.start + 2 * DAY)
        again = self.read_bar(line, *week)
        line.pan_gantt_write({"pan_rental_stop": self.start + DAY}, self.seen(again))
        self.assertEqual(line.order_id.pan_rental_stop, self.start + DAY)

    def test_late_bar_runs_on_to_now(self):
        order = self.make_order(self.drill, confirm=True)
        self.make_past(order, ago=10 * DAY)
        line, now = order.order_line, fields.Datetime.now()
        self.assertFalse(self.read_bar(line, now - 2 * DAY, now + DAY))
        self.hand_over(order, "pickup", date=order.pan_rental_start)
        bar = self.read_bar(line, now - 2 * DAY, now + DAY)
        self.assertGreaterEqual(
            fields.Datetime.to_datetime(bar["pan_rental_stop"]), now
        )
        self.assertEqual(bar["pan_schedule_return"], order.pan_rental_stop)
        self.assertFalse(self.read_bar(line, now + DAY, now + 5 * DAY))
        stop = now.replace(microsecond=0) + 2 * DAY
        line.pan_gantt_write({"pan_rental_stop": stop}, self.seen(bar))
        self.assertEqual(order.pan_rental_stop, stop)
        with self.assertRaisesRegex(UserError, "Somebody changed this"):
            line.pan_gantt_write({"pan_rental_stop": now + 3 * DAY}, self.seen(bar))

    def test_number_on_the_bar(self):
        line = self.make_order(self.chair, 5).order_line
        self.assertEqual(line.pan_schedule_quantity, "5 x")

    def test_two_shops(self):
        """The bars are of all shops, and so are the pieces and what is free."""
        if "stock.warehouse" not in self.env:
            # Without Inventory there is one shop.
            self.assertFalse(self.env["sale.order"]._pan_get_warehouse())
            return
        warehouses = self.env["stock.warehouse"]
        here = warehouses.search([("company_id", "=", self.company.id)], limit=1)
        there = warehouses.create(
            {"name": "North", "code": "NRD", "company_id": self.company.id}
        )
        saw = self.make_product("Saw", {self.day: 10}, is_storable=True)
        for warehouse, quantity in ((here, 2), (there, 3)):
            self.env["stock.quant"]._update_available_quantity(
                saw, warehouse.lot_stock_id, quantity
            )
        self.make_order(saw, 1, confirm=True, warehouse_id=there.id)
        self.assertEqual(self.load()["info"][saw.id]["note"], "5 pieces, 4 free")
