# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import Form, tagged

from .common import PlannedCase, utc

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


@tagged("post_install", "-at_install")
class TestDivided(PlannedCase):
    """A planner divides one photographer over two people: Ann from 9 to 12, Bob from 12 to 15."""

    def setUp(self):
        super().setUp()
        self.order = self.make_order(
            self.photo, start=utc(14, 9), days=0.25, confirm=True
        )
        self.line = self.order.order_line
        self.first = self.shifts(self.order)
        self.first.write({"resource_id": self.ann.id, "stop": utc(14, 12)})
        self.second = self.divide(self.first, self.bob, utc(14, 12), utc(14, 15))

    def divide(self, shift, resource, start, stop):
        return shift.copy(
            {
                "sale_line_id": shift.sale_line_id.id,
                "resource_id": resource.id,
                "start": start,
                "stop": stop,
            }
        )

    def rows(self, order=None):
        shifts = self.shifts(order or self.order).sorted("start")
        return [(shift.resource_id, shift.start, shift.stop) for shift in shifts]

    def told(self, function):
        """What planners hear while this is done."""
        self.user("divided planner", "pan_planning.group_planner")
        told = []

        def message_notify(records, **values):
            told.append(values["subject"])

        thread = self.env.registry["mail.thread"]
        with patch.object(thread, "message_notify", message_notify):
            function()
        return told

    def test_any_change(self):
        before = self.rows()
        self.line.price_unit = 5
        self.order.order_line = [Command.create({"product_id": self.drill.id})]
        self.order.order_line = [Command.create({"product_id": self.room.id})]
        rooms = self.shifts(self.order).filtered(lambda s: s.resource_id in self.rooms)
        self.assertEqual(len(rooms), 1)
        self.assertEqual(self.shifts(self.order) - rooms, self.first | self.second)
        self.assertEqual(
            before,
            [(self.ann, utc(14, 9), utc(14, 12)), (self.bob, utc(14, 12), utc(14, 15))],
        )
        self.assertEqual(self.order.pan_shift_count, "2 / 2")

    def test_longer_and_another_day(self):
        self.order.pan_rental_stop += HOUR
        self.assertEqual(
            self.rows(),
            [(self.ann, utc(14, 9), utc(14, 12)), (self.bob, utc(14, 12), utc(14, 16))],
        )
        self.order.write(
            {"pan_rental_start": utc(15, 9), "pan_rental_stop": utc(15, 16)}
        )
        self.assertEqual(
            self.rows(),
            [(self.ann, utc(15, 9), utc(15, 12)), (self.bob, utc(15, 12), utc(15, 16))],
        )

    def test_it_is_one_photographer(self):
        free = self.photo._pan_get_free(
            self.order.pan_rental_start,
            self.order.pan_rental_stop,
            self.company,
            order=self.order,
        )
        self.assertEqual(free[self.photo], 1)
        with self.assertRaises(UserError):
            self.line.product_uom_qty = 2
        self.leave(self.bob, utc(14, 23))
        # Ann is free after 12.
        self.assertEqual(self.free(self.photo, utc(14, 13), 0.05), 1)

    def test_one_more(self):
        self.shifts(self.order).resource_id.pan_role_ids = self.photo_role
        cid = self.env["hr.employee"].create(
            {
                "name": "Cid",
                "company_id": self.company.id,
                "resource_calendar_id": self.calendar.id,
                "tz": "Europe/Amsterdam",
            }
        )
        cid.resource_id.pan_role_ids = self.photo_role
        self.line.product_uom_qty = 2
        new = self.shifts(self.order) - self.first - self.second
        self.assertEqual(new.resource_id, cid.resource_id)
        self.assertEqual((new.start, new.stop), (utc(14, 9), utc(14, 15)))
        self.line.product_uom_qty = 1
        self.assertEqual(self.shifts(self.order), self.first | self.second)

    def test_no_time_left_for_a_part(self):
        told = self.told(lambda: self.order.write({"pan_rental_stop": utc(14, 11)}))
        self.assertEqual(self.rows(), [(self.ann, utc(14, 9), utc(14, 11))])
        self.assertTrue(any("Bob" in text and "Check" in text for text in told))

    def test_does_not_fit_any_more(self):
        """Bob is off the next day: one of the two does all of it, and the planners look at it."""
        self.leave(self.bob, utc(15, 1))
        told = self.told(
            lambda: self.order.write(
                {"pan_rental_start": utc(15, 9), "pan_rental_stop": utc(15, 15)}
            )
        )
        self.assertEqual(self.rows(), [(self.ann, utc(15, 9), utc(15, 15))])
        self.assertTrue(any("Check the shifts of Ann, Bob" in text for text in told))

    def test_undo_only_with_both_parts(self):
        before = self.order._pan_get_undo_state()
        self.order.pan_rental_stop += HOUR
        offer = self.order._pan_offer_undo(before)
        self.order._pan_undo_move(offer["token"])
        self.assertEqual(self.order._pan_get_undo_state(), before)
        self.order.pan_rental_stop = utc(14, 11)
        self.assertEqual(len(self.shifts(self.order)), 1)
        # Bob's part is gone, and Undo cannot bring it back.
        self.assertFalse(self.order._pan_offer_undo(before))

    def test_an_open_part(self):
        self.second.resource_id = False
        self.assertEqual(self.order.pan_shift_count, "0 / 1")
        self.line.price_unit = 5
        self.order.pan_rental_stop += HOUR
        self.assertEqual(self.shifts(self.order), self.first | self.second)

    def test_another_room_halfway(self):
        order = self.make_order(self.room, days=4, confirm=True)
        shift = self.shifts(order)
        other = (self.rooms - shift.resource_id)[0]
        half = self.start + 2 * DAY
        shift.stop = half
        first = shift.resource_id
        self.divide(shift, other, half, order.pan_rental_stop)
        order.pan_rental_stop += DAY
        self.assertEqual(
            self.rows(order),
            [(first, self.start, half), (other, half, self.start + 5 * DAY)],
        )
        # In each half of it one room is taken.
        self.assertEqual(self.free(self.room, self.start, 1), 2)
        self.assertEqual(self.free(self.room, half, 1), 2)


@tagged("post_install", "-at_install")
class TestReleased(PlannedCase):
    """No shift stays that nobody releases."""

    def test_quantity_zero(self):
        order = self.make_order(self.room, 3, confirm=True)
        order.order_line.product_uom_qty = 0
        self.assertFalse(self.shifts(order))
        self.assertEqual(self.free(self.room), 3)
        self.make_order(self.room, 3, confirm=True)._action_cancel()
        order.order_line.product_uom_qty = 2
        self.assertEqual(len(self.shifts(order).resource_id), 2)

    def test_another_product(self):
        order = self.make_order(self.room, days=0.25, confirm=True)
        # Projects does not let anybody change a service on an order; without it Odoo does.
        lines = self.env.registry["sale.order.line"]
        free = patch.object(
            lines,
            "_compute_product_updatable",
            lambda records: records.update({"product_updatable": True}),
        )
        free.start()
        self.addCleanup(free.stop)
        self.env.invalidate_all()
        order.order_line.product_id = self.photo
        self.assertLessEqual(self.shifts(order).resource_id, self.people)
        self.assertEqual(len(self.shifts(order)), 1)
        order.order_line.product_id = self.drill
        self.assertFalse(self.shifts(order))

    def test_not_off_while_rented(self):
        """Off would let go of the rooms, and stop counting them."""
        order = self.make_order(self.room, 2, confirm=True)
        shifts = self.shifts(order)
        template = self.room.product_tmpl_id
        for vals in (
            {"pan_is_planned": False},
            {"pan_rent_ok": False},
            {"pan_planning_role_id": False},
            {"type": "consu"},
        ):
            with self.subTest(vals), self.assertRaises(UserError):
                template.write(vals)
        with self.assertRaises(UserError), Form(template) as form:
            form.pan_is_planned = False
        template.invalidate_recordset()
        self.assertEqual(self.shifts(order), shifts)
        with freeze_time(order.pan_rental_stop + HOUR):
            template.pan_is_planned = False
        self.assertEqual(self.shifts(order), shifts)

    def test_off_after_cancelling(self):
        order = self.make_order(self.room, confirm=True)
        self.make_order(self.room)
        order._action_cancel()
        self.room.pan_is_planned = False
        self.assertFalse(self.room.pan_is_planned)

    def test_another_field_or_role(self):
        order = self.make_order(self.room, confirm=True)
        self.room.product_tmpl_id.write({"name": "Suite", "pan_is_planned": True})
        self.assertEqual(len(self.shifts(order)), 1)
        self.room.pan_planning_role_id = self.photo_role
        self.assertEqual(len(self.shifts(order)), 1)

    def test_a_photographer_is_no_room(self):
        """What is free of the rooms does not count the photographer on the same order."""
        order = self.make_order(self.room, 2, days=0.25)
        order.order_line = [Command.create({"product_id": self.photo.id})]
        order.action_confirm()
        free = self.room._pan_get_free(
            order.pan_rental_start, order.pan_rental_stop, self.company, order=order
        )
        self.assertEqual(free[self.room], 3)
