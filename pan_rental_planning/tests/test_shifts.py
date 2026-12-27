# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from ..hooks import post_init_hook
from .common import PlannedCase, utc

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


@tagged("post_install", "-at_install")
class TestShifts(PlannedCase):
    """The shifts of a rental follow the rental."""

    def test_a_shift_per_room(self):
        order = self.make_order(self.room, 2, confirm=True)
        shifts = self.shifts(order)
        self.assertEqual(len(shifts.resource_id & self.rooms), 2)
        self.assertEqual(
            self.times(order), {(order.pan_rental_start, order.pan_rental_stop)}
        )
        self.assertEqual(shifts.role_id, self.room_role)
        self.assertEqual(shifts.sale_line_id, order.order_line)
        self.assertEqual(order.order_line.pan_resource_ids, shifts.resource_id)
        self.assertEqual(order.pan_shift_count, "2 / 2")
        # Not hours to plan on some other day.
        self.assertEqual(order.order_line.pan_to_plan_hours, 0)

    def test_a_room_is_published_and_a_person_not(self):
        mails = self.env["mail.mail"].search_count([])
        order = self.make_order(self.room, 1, days=0.25)
        order.order_line = [(0, 0, {"product_id": self.photo.id})]
        order.action_confirm()
        states = {shift.resource_type: shift.state for shift in self.shifts(order)}
        self.assertEqual(states, {"material": "published", "user": "draft"})
        self.assertEqual(self.env["mail.mail"].search_count([]), mails)

    def test_not_free_is_refused(self):
        self.shift(self.rooms[0])
        order = self.make_order(self.room, 3)
        self.assertIn("3 asked, 2 free", order.pan_rental_warning)
        with self.assertRaises(UserError):
            order.action_confirm()
        self.assertEqual(order.state, "draft")

    def test_who_has_no_planning_can_confirm(self):
        seller = self.salesman("room seller")
        order = self.make_order(self.room, 2, user_id=seller.id).with_user(seller)
        order.action_confirm()
        order.pan_rental_stop += DAY
        self.assertEqual(order.pan_shift_count, "2 / 2")
        self.assertEqual(len(order.order_line.pan_resource_ids.mapped("name")), 2)
        order._action_cancel()
        self.assertFalse(self.shifts(order))

    def test_confirmed_anyway(self):
        """A sales administrator says yes: what does not fit is an open shift."""
        manager = self.salesman("room manager", "sales_team.group_sale_manager")
        self.shift(self.rooms[0])
        order = self.make_order(self.room, 3).with_user(manager)
        order.with_context(pan_confirm_short=True).action_confirm()
        shifts = self.shifts(order)
        self.assertEqual(len(shifts), 3)
        self.assertEqual(len(shifts.resource_id), 2)
        self.assertTrue(order.pan_is_short)
        self.assertEqual(order.pan_shift_count, "2 / 3")
        self.assertIn(
            order.sudo(), self.env["sale.order"].search([("pan_is_short", "=", True)])
        )

    def test_one_person_with_two_roles(self):
        """Each of the two is free; together they are not."""
        waiter = self.env["pan.planning.role"].create({"name": "Waiter"})
        self.ann.pan_role_ids |= waiter
        self.leave(self.bob)
        order = self.make_order(self.photo, start=utc(14, 9), days=0.25)
        order.order_line = [
            (0, 0, {"product_id": self.make_planned("Waiter", waiter).id})
        ]
        with self.assertRaises(UserError):
            order.action_confirm()

    # ---------------------------------------------------------------------------------------------- following

    def test_another_period(self):
        order = self.make_order(self.room, 2, confirm=True)
        rooms = self.shifts(order).resource_id
        for start, days in ((self.start, 5), (self.start + DAY, 2)):
            period = start, start + timedelta(days=days)
            order.write({"pan_rental_start": period[0], "pan_rental_stop": period[1]})
            self.assertEqual(self.times(order), {period})
            self.assertEqual(self.shifts(order).resource_id, rooms)
        self.assertEqual(set(self.shifts(order).mapped("to_resend")), {False})

    def test_another_period_takes_another_room(self):
        order = self.make_order(self.room, 1, confirm=True)
        room = self.shifts(order).resource_id
        self.shift(room, self.start + 4 * DAY)
        order.pan_rental_stop += 3 * DAY
        self.assertNotEqual(self.shifts(order).resource_id, room)
        self.assertEqual(len(self.shifts(order)), 1)

    def test_who_is_in_a_room_does_not_move(self):
        order = self.make_order(self.room, 1, confirm=True)
        room = self.shifts(order).resource_id
        self.shift(room, self.start + 4 * DAY)
        with freeze_time(self.start + HOUR):
            with self.assertRaises(UserError):
                order.pan_rental_stop += 3 * DAY

    def test_a_longer_period_that_does_not_fit(self):
        order = self.make_order(self.room, 1, confirm=True)
        self.make_order(self.room, 3, self.start + 4 * DAY, confirm=True)
        with self.assertRaises(UserError):
            order.pan_rental_stop += 3 * DAY

    def test_more_and_fewer(self):
        order = self.make_order(self.room, 1, confirm=True)
        first = self.shifts(order)
        order.order_line.product_uom_qty = 3
        self.assertEqual(self.shifts(order).resource_id, self.rooms)
        order.order_line.product_uom_qty = 1
        self.assertEqual(self.shifts(order), first)
        with self.assertRaises(UserError):
            order.order_line.product_uom_qty = 4

    def test_cancel_and_again(self):
        order = self.make_order(self.room, 2, confirm=True)
        order._action_cancel()
        self.assertFalse(self.shifts(order))
        self.assertEqual(self.free(self.room), 3)
        order.action_draft()
        order.action_confirm()
        self.assertEqual(len(self.shifts(order)), 2)

    def test_back_sooner(self):
        self.room.pan_service_pickup = True
        order = self.make_order(self.room, 2, confirm=True)
        with freeze_time(self.start + HOUR):
            self.hand_over(order, "pickup")
        with freeze_time(self.start + DAY):
            self.hand_over(order, "return", 1)
            # One of the two is back, and nobody knows which.
            self.assertEqual(self.times(order), {(self.start, order.pan_rental_stop)})
            self.assertEqual(self.free(self.room, self.start + DAY, 1), 1)
            self.hand_over(order, "return")
            self.assertEqual(self.times(order), {(self.start, self.start + DAY)})
            self.assertEqual(self.free(self.room, self.start + DAY, 1), 3)
            order.order_line.pan_handover_ids[:1].action_undo()
            self.assertEqual(self.times(order), {(self.start, order.pan_rental_stop)})

    def test_picked_up_sooner(self):
        self.room.pan_service_pickup = True
        order = self.make_order(self.room, 1, confirm=True)
        with freeze_time(self.start - DAY):
            self.hand_over(order, "pickup")
        self.assertEqual(self.times(order), {(self.start - DAY, order.pan_rental_stop)})

    # -------------------------------------------------------------------------------------------- the planner

    def test_another_room_by_the_planner(self):
        order = self.make_order(self.room, 1, confirm=True)
        shift = self.shifts(order)
        other = (self.rooms - shift.resource_id)[0]
        shift.resource_id = other
        self.assertEqual(order.order_line.pan_resource_ids, other)
        order.pan_rental_stop += DAY
        self.assertEqual(self.shifts(order), shift)
        self.assertEqual(shift.resource_id, other)
        self.assertFalse(order.pan_is_short)

    def test_somebody_without_the_role(self):
        self.ann.pan_role_ids = False
        order = self.make_order(self.photo, start=utc(14, 9), days=0.25, confirm=True)
        self.shifts(order).resource_id = self.ann
        self.env.invalidate_all()
        self.assertFalse(order.pan_is_short)
        order.pan_rental_start += HOUR
        self.assertEqual(self.shifts(order).resource_id, self.ann)

    def test_other_hours_by_the_planner(self):
        """Ann comes on the second day only. A longer rental leaves that; one on other days takes it along."""
        order = self.make_order(self.photo, start=utc(14, 9), days=2, confirm=True)
        shift = self.shifts(order)
        shift.write({"start": utc(15, 10), "stop": utc(15, 14)})
        order.pan_rental_stop += DAY
        self.assertEqual((shift.start, shift.stop), (utc(15, 10), utc(15, 14)))
        order.write({"pan_rental_start": utc(21, 9), "pan_rental_stop": utc(24, 9)})
        self.assertEqual((shift.start, shift.stop), (utc(22, 10), utc(22, 14)))

    def test_the_clock_goes_back(self):
        """10:00 stays 10:00 for a rental that moves over the last Sunday of October."""
        before = datetime(2031, 10, 21, 7), datetime(2031, 10, 21, 15)
        after = datetime(2031, 10, 28, 8), datetime(2031, 10, 28, 16)
        order = self.make_order(
            self.photo,
            pan_rental_start=before[0],
            pan_rental_stop=before[1],
            confirm=True,
        )
        shift = self.shifts(order)
        shift.start += HOUR
        order.write({"pan_rental_start": after[0], "pan_rental_stop": after[1]})
        self.assertEqual((shift.start, shift.stop), (after[0] + HOUR, after[1]))

    def test_a_copied_week_has_no_rental(self):
        order = self.make_order(self.room, 1, confirm=True)
        monday = fields.Date.to_date("2031-01-20")
        self.assertFalse(self.env["pan.planning.shift"]._copy_week(monday))
        planner = self.user("copying planner", "pan_planning.group_planner")
        shift = self.env["pan.planning.shift"].with_user(planner)
        self.assertFalse(shift._copy_week(monday), "who may not read orders too")
        self.assertFalse(self.shifts(order).copy().sale_line_id)

    def test_people_are_told_by_the_planner(self):
        planner = self.user("room planner", "pan_planning.group_planner")
        order = self.make_order(self.photo, start=utc(14, 9), days=0.25, confirm=True)
        shift = self.shifts(order)
        shift._publish()
        told = []
        thread = self.env.registry["mail.thread"]

        def message_notify(records, **values):
            told.append((values["partner_ids"], values["subject"]))

        with patch.object(thread, "message_notify", message_notify):
            order.pan_rental_stop += HOUR
            self.assertTrue(shift.to_resend)
            self.assertIn(planner.partner_id.ids, [row[0] for row in told])
            self.assertIn(order.name, told[0][1])
            shift._publish()
            told.clear()
            order._action_cancel()
        self.assertIn(planner.partner_id.ids, [row[0] for row in told])
        self.assertTrue(
            self.env["pan.planning.cancelled"].search(
                [("resource_id", "=", shift.exists().resource_id.id or self.ann.id)]
            )
            | self.env["pan.planning.cancelled"].search(
                [("resource_id", "=", self.bob.id)]
            )
        )

    def test_orders_from_before(self):
        self.room.pan_is_planned = False
        order = self.make_order(self.room, 4, confirm=True)
        manager = self.user("product manager", "product.group_product_manager")
        self.room.with_user(manager).pan_is_planned = True
        shifts = self.shifts(order)
        self.assertEqual((len(shifts), len(shifts.resource_id)), (4, 3))
        post_init_hook(self.env)
        self.assertEqual(len(self.shifts(order)), 4)

    def test_the_button(self):
        order = self.make_order(self.room, 1, confirm=True)
        planner = self.user(
            "button planner",
            "pan_planning.group_planner",
            "sales_team.group_sale_salesman_all_leads",
        )
        action = order.with_user(planner).action_pan_rental_shifts()
        found = self.env["pan.planning.shift"].search(action["domain"])
        self.assertIn(self.shifts(order), found)
        self.assertFalse(found.resource_id & self.people)

    def test_undo_gives_the_same_room(self):
        order = self.make_order(self.room, days=1, confirm=True)
        room = order.order_line.pan_resource_ids
        self.assertTrue(order.pan_has_resources)
        self.shift(room, self.start + 7 * DAY)
        before = order._pan_get_undo_state()
        order.write(
            {
                "pan_rental_start": self.start + 7 * DAY,
                "pan_rental_stop": self.start + 8 * DAY,
            }
        )
        self.assertNotEqual(order.order_line.pan_resource_ids, room)
        order._pan_undo_move(order._pan_offer_undo(before)["token"])
        self.assertEqual(order.order_line.pan_resource_ids, room)
        self.assertEqual(order._pan_get_undo_state(), before)
        # Nobody has to tell a room.
        self.assertFalse(self.shifts(order).to_resend)

    def test_no_column_without_resources(self):
        order = self.make_order(self.drill, confirm=True)
        self.assertFalse(order.pan_has_resources)
        arch = self.env["sale.order"].get_view(
            self.env.ref("sale.view_order_form").id, "form"
        )["arch"]
        self.assertIn("not parent.pan_has_resources", arch)
