# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import PlannedCase, utc


@tagged("post_install", "-at_install")
class TestFree(PlannedCase):
    """How many can be rented is who has the role and is free all the time."""

    def test_as_many_as_have_the_role(self):
        self.assertEqual(self.free(self.room), 3)
        self.assertEqual(self.room.product_tmpl_id.pan_rental_pieces, 3)
        self.rooms[0].active = False
        self.assertEqual(self.free(self.room), 2)

    def test_the_typed_number_does_not_count(self):
        self.room.pan_rental_pieces = 50
        self.assertEqual(self.free(self.room), 3)

    def test_not_planned_is_counted_by_pieces(self):
        self.room.pan_is_planned = False
        self.room.pan_rental_pieces = 50
        self.assertEqual(self.free(self.room), 50)
        order = self.make_order(self.room, 7, confirm=True)
        self.assertFalse(self.shifts(order))

    def test_a_shift_and_time_off(self):
        self.shift(self.rooms[0], hours=1)
        self.assertEqual(self.free(self.room), 2)
        self.leave(self.rooms[1])
        self.assertEqual(self.free(self.room), 1)
        self.assertEqual(self.free(self.room, self.start + timedelta(days=5)), 3)

    def test_each_free_half_of_the_time_is_not_one(self):
        self.shift(self.rooms[0], self.start)
        self.shift(self.rooms[1], self.start + timedelta(days=1))
        self.shift(self.rooms[2], self.start + timedelta(days=2))
        self.assertEqual(self.free(self.room), 0)

    def test_a_room_by_night_and_a_photographer_not(self):
        night = utc(14, 20)
        self.assertTrue(self.rooms.calendar_id)
        self.assertEqual(self.free(self.room, night, 0.5), 3)
        order = self.make_order(self.room, 3, night, days=0.5, confirm=True)
        self.assertEqual(self.shifts(order).resource_id, self.rooms)
        self.assertEqual(self.free(self.photo, night, 0.1), 0)
        self.assertEqual(self.free(self.photo, utc(14, 9), 0.25), 2)
        # Sunday.
        self.assertEqual(self.free(self.photo, utc(19, 9), 0.25), 0)

    def test_a_photographer_for_days(self):
        self.assertEqual(self.free(self.photo, days=2), 2)
        self.leave(self.ann)
        self.assertEqual(self.free(self.photo, days=2), 1)

    def test_a_closing_day_closes_no_room(self):
        self.leave(self.env["resource.resource"])
        self.assertEqual(self.free(self.room), 3)
        self.assertEqual(self.free(self.photo, utc(14, 11), 0.1), 0)

    def test_a_rental_that_is_confirmed(self):
        order = self.make_order(self.room, 2, confirm=True)
        self.assertEqual(self.free(self.room), 1)
        self.assertEqual(self.free(self.room, order=order), 3)

    def test_two_products_share_the_rooms(self):
        breakfast = self.make_planned("Room with Breakfast", self.room_role)
        self.make_order(breakfast, 2, confirm=True)
        self.assertEqual(self.free(self.room), 1)
        order = self.make_order(self.room, 1)
        order.order_line = [(0, 0, {"product_id": breakfast.id})]
        self.assertIn("1 asked, 0 free", order.pan_rental_warning)
        with self.assertRaises(UserError):
            order.action_confirm()

    def test_who_is_paying_keeps_a_room(self):
        breakfast = self.make_planned("Room with Breakfast", self.room_role)
        order = self.make_order(breakfast, 2)
        order._pan_hold()
        self.assertFalse(self.shifts(order))
        self.assertEqual(self.free(self.room), 1)

    def test_preparation(self):
        self.room.pan_preparation_hours = 4
        self.make_order(self.room, 3, days=1, confirm=True)
        after = self.start + timedelta(days=1)
        self.assertEqual(self.free(self.room, after + timedelta(hours=3), 1), 0)
        self.assertEqual(self.free(self.room, after + timedelta(hours=4), 1), 3)
        before = self.start - timedelta(days=1)
        self.assertEqual(self.free(self.room, before - timedelta(hours=3), 1), 0)
        self.assertEqual(self.free(self.room, before - timedelta(hours=4), 1), 3)

    def test_preparation_decides_which_room(self):
        self.room.pan_preparation_hours = 4
        first = self.make_order(self.room, 1, days=1, confirm=True)
        taken = self.shifts(first).resource_id
        others = self.make_order(
            self.room, 2, self.start + timedelta(days=1), confirm=True
        )
        self.assertNotIn(taken, self.shifts(others).resource_id)

    def test_a_room_whose_shift_is_shorter_is_still_rented(self):
        order = self.make_order(self.room, 3, confirm=True)
        self.shifts(order).write({"stop": self.start + timedelta(hours=1)})
        self.assertEqual(self.free(self.room, self.start + timedelta(days=2), 1), 0)
        other = self.make_order(self.room, 1, self.start + timedelta(days=2))
        with self.assertRaises(UserError):
            other.action_confirm()

    def test_none_with_the_role(self):
        role = self.env["pan.planning.role"].create({"name": "Boat"})
        boat = self.make_planned("Boat", role)
        order = self.make_order(boat)
        self.assertIn("there are none", order.pan_rental_warning)
        action = order.action_pan_set_pieces()
        self.assertEqual(
            (action["res_model"], action["res_id"]), ("pan.planning.role", role.id)
        )

    def test_the_product_form(self):
        form = Form(self.room.product_tmpl_id)
        self.assertEqual(form.pan_rental_pieces, 3)
        with self.assertRaises(AssertionError):
            form.pan_rental_pieces = 5

    def test_the_calendar_of_the_shop(self):
        """Its days come from the uses and the pieces: a resource is never two at once."""
        self.shift(self.rooms[0], hours=24)
        self.shift(self.rooms[0], hours=24)
        self.leave(self.rooms[0])
        away = self.room._pan_get_away(
            self.start - timedelta(days=3), self.start + timedelta(days=9), self.company
        )[self.room]
        self.assertEqual(sum(use.quantity for use in away), 1)

    def test_queries(self):
        """As many rooms and orders as there are: not a query for each."""
        for day in range(8):
            self.make_order(
                self.room, 3, self.start + timedelta(days=2 * day), days=1, confirm=True
            )
        self.env.flush_all()
        counts = []
        for days in (1, 16):
            self.env.invalidate_all()
            before = self.env.cr.sql_log_count
            self.free(self.room, days=days)
            counts.append(self.env.cr.sql_log_count - before)
        self.assertLessEqual(counts[1], counts[0] + 3)


@tagged("post_install", "-at_install")
class TestSchedule(PlannedCase):
    def test_a_row_per_room(self):
        lines = self.env["sale.order.line"]
        rows = lines._pan_get_schedule_rows("pan_resource_ids")
        self.assertLessEqual(self.rooms | self.people, rows)
        notes = lines._pan_get_schedule_notes(rows)
        self.assertEqual(notes[self.rooms[0].id], "Room")
        order = self.make_order(self.room, 2, confirm=True)
        self.assertEqual(len(order.order_line.pan_resource_ids & self.rooms), 2)
        found = lines.search([("pan_resource_ids", "in", self.rooms.ids)])
        self.assertEqual(found, order.order_line)
