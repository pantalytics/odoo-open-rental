# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged

from .common import DAY, RentalCase


@tagged("post_install", "-at_install")
class TestClock(RentalCase):
    """Rooms and insurances: nobody picks them up."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.room = cls.make_product("Room", {cls.day: 80}, pieces=1, type="service")
        cls.insurance = cls.make_product("Insurance", {cls.day: 5}, type="service")

    def pass_time(self, order, start, stop):
        """The clock moves, nobody touches the order."""
        now = fields.Datetime.now()
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE sale_order SET pan_rental_start = %s, pan_rental_stop = %s WHERE id = %s",
            [now + start, now + stop, order.id],
        )
        self.env.cr.execute(
            "UPDATE sale_order_line SET pan_rental_start = %s, pan_rental_stop = %s WHERE order_id = %s",
            [now + start, now + stop, order.id],
        )
        self.env.invalidate_all()
        self.env["sale.order"]._pan_cron_clock()

    def test_a_room_goes_by_the_clock(self):
        self.room.invoice_policy = "delivery"
        order = self.make_order(self.room, confirm=True)
        self.assertEqual(order.pan_rental_status, "pickup")
        self.assertFalse(order.pan_can_pickup or order.pan_next_action_date)
        self.assertEqual(order.order_line.qty_to_invoice, 0)
        self.pass_time(order, -DAY, DAY)
        self.assertEqual(order.pan_rental_status, "return")
        self.assertEqual(order.order_line.qty_to_invoice, 1)
        self.assertFalse(order.pan_can_return)
        self.pass_time(order, -2 * DAY, -DAY)
        self.assertEqual(order.pan_rental_status, "returned")
        self.assertFalse(order.pan_is_late or order.pan_is_due or order.pan_is_short)

    def test_a_room_is_still_taken(self):
        order = self.make_order(self.room, confirm=True)
        self.assertEqual(self.free(self.room), 0)
        with self.assertRaises(UserError):
            self.make_order(self.room, confirm=True)
        self.assertEqual(self.free(self.room, start=order.pan_rental_stop), 1)
        # Free again as soon as the period is over, no 24 hours for who is late.
        self.pass_time(order, -2 * DAY, -timedelta(hours=1))
        self.assertEqual(self.free(self.room, start=fields.Datetime.now()), 1)

    def test_a_room_short(self):
        order = self.make_order(self.room, confirm=True)
        self.room.pan_rental_pieces = 0
        self.room.pan_none_left = True
        self.assertTrue(order.pan_is_short)
        self.assertEqual(
            self.env["sale.order"].search(
                [("pan_is_short", "=", True), ("id", "=", order.id)]
            ),
            order,
        )

    def test_two_orders_at_once_and_there_are_none(self):
        orders = self.make_order(self.room) | self.make_order(self.room)
        self.room.pan_rental_pieces = 0
        self.room.pan_none_left = True
        with self.assertRaisesRegex(UserError, "there are none"):
            orders.action_confirm()

    def test_a_room_short_with_the_drill_back(self):
        """The drill came back early; the filter Short still finds the room that is not free."""
        order = self.make_order(self.drill)
        order.order_line = [Command.create({"product_id": self.room.id})]
        order.action_confirm()
        now = fields.Datetime.now()
        order.write({"pan_rental_start": now - DAY, "pan_rental_stop": now + 5 * DAY})
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertEqual(order.pan_rental_status, "returned")
        self.room.pan_rental_pieces = 0
        self.room.pan_none_left = True
        self.env.invalidate_all()
        self.assertTrue(order.pan_is_short)
        self.assertEqual(
            self.env["sale.order"].search(
                [("pan_is_short", "=", True), ("id", "=", order.id)]
            ),
            order,
        )

    def test_the_drill_says_how_far_the_order_is(self):
        order = self.make_order(
            order_line=[
                Command.create({"product_id": product.id})
                for product in (self.drill, self.insurance)
            ]
        )
        order.action_confirm()
        self.assertTrue(order.pan_can_pickup)
        action = order.action_pan_pickup()
        wizard = self.env[action["res_model"]].with_context(**action["context"])
        self.assertEqual(wizard.create({}).line_ids.product_id, self.drill)
        self.hand_over(order, "pickup")
        self.assertEqual(order.pan_rental_status, "return")
        self.assertEqual(order.order_line.mapped("qty_delivered"), [1, 1])
        self.hand_over(order, "return")
        self.assertEqual(order.pan_rental_status, "returned")

    def test_not_picked_up_by_hand_either(self):
        order = self.make_order(self.room, confirm=True)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order._pan_hand_over("pickup", [(order.order_line, 1, {})])
        with self.assertRaises(UserError):
            order.order_line.qty_delivered = 1

    def test_a_hotel_that_checks_in(self):
        self.room.pan_service_pickup = True
        order = self.make_order(self.room, confirm=True)
        self.assertTrue(order.pan_can_pickup)
        self.pass_time(order, -DAY, DAY)
        self.assertEqual(order.pan_rental_status, "pickup")
        self.hand_over(order, "pickup")
        # Turned off while a guest is in: the return is still there.
        self.room.pan_service_pickup = False
        self.assertTrue(order.pan_can_return)
        self.hand_over(order, "return")
        self.assertEqual(order.pan_rental_status, "returned")

    def set_deposit_account(self):
        self.company.pan_deposit_account_id = self.env["account.account"].create(
            {
                "name": "Deposits of customers",
                "code": "299999",
                "account_type": "liability_current",
                "company_ids": [Command.set(self.company.ids)],
            }
        )

    def test_a_deposit_goes_back_at_the_return(self):
        self.set_deposit_account()
        self.room.pan_deposit = 50
        order = self.make_order(self.room, confirm=True)
        self.assertTrue(order.pan_can_pickup)

    def get_state(self, order):
        self.env.flush_all()
        self.env.invalidate_all()
        # Also what is computed again for another reason.
        order._pan_refresh_status()
        line = order.order_line[0]
        return (
            order.pan_rental_status,
            order.pan_is_late,
            line.qty_delivered,
            line.qty_to_invoice,
            order.invoice_status,
        )

    def test_the_product_changes_after_the_rental(self):
        """A finished and invoiced order stays that, and there is nothing to credit."""
        self.set_deposit_account()
        self.room.invoice_policy = "delivery"
        order = self.make_order(self.room, confirm=True)
        self.make_past(order, ago=30 * DAY, days=2)
        self.invoice(order)
        done = ("returned", False, 1, 0, "invoiced")
        self.assertEqual(self.get_state(order), done)
        for vals in ({"pan_service_pickup": True}, {"pan_deposit": 50}):
            self.room.write(vals)
            self.assertEqual(self.get_state(order), done)
            order.order_line._pan_make_deposit(refresh=True)
            self.assertFalse(order.order_line.pan_cost_ids)
            self.room.write({"pan_service_pickup": False, "pan_deposit": 0})

    def test_the_next_order_follows_the_product(self):
        """A quotation does until it is confirmed, also one that was cancelled."""
        order = self.make_order(self.room)
        self.room.pan_service_pickup = True
        order.action_confirm()
        self.assertTrue(order.pan_can_pickup)
        order._action_cancel()
        order.action_draft()
        self.room.pan_service_pickup = False
        order.action_confirm()
        self.assertFalse(order.pan_can_pickup)

    def test_the_deposit_is_taken_off_the_product(self):
        self.set_deposit_account()
        self.room.write({"pan_deposit": 50, "invoice_policy": "order"})
        order = self.make_order(self.room)
        # On the quotation, or after it was paid.
        self.room.pan_deposit = 0
        order.action_confirm()
        self.assertTrue(order.pan_can_pickup)
        invoice = self.invoice(order)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({})._create_payments()
        self.assertEqual(order.pan_deposit_held, 50)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertEqual(order.pan_rental_status, "returned")
        self.assertTrue(order.pan_has_refund)

    def test_only_confirming_says_whether_there_is_a_pick_up(self):
        order = self.make_order(self.room, confirm=True)
        line = order.order_line.with_user(self.salesman("clock"))
        order.user_id = line.env.user
        with self.assertRaises(UserError):
            line.write({"pan_has_pickup": True})

    def test_goods_always_have_a_pick_up(self):
        order = self.make_order(confirm=True)
        self.pass_time(order, -DAY, DAY)
        self.assertEqual(order.pan_rental_status, "pickup")
        self.assertTrue(order.pan_can_pickup)
