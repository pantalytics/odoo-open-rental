# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .common import DAY, RentalCase


@tagged("post_install", "-at_install")
class TestHandover(RentalCase):
    def test_all_at_once(self):
        order = self.make_order(quantity=2, confirm=True)
        self.assertEqual(order.pan_rental_status, "pickup")
        self.hand_over(order, "pickup")
        self.assertEqual(order.pan_rental_status, "return")
        self.assertEqual(order.order_line.qty_delivered, 2)
        self.hand_over(order, "return")
        self.assertEqual(order.pan_rental_status, "returned")
        # It was delivered, also now that it is back.
        self.assertEqual(order.order_line.qty_delivered, 2)
        self.assertEqual(len(order.order_line), 1)

    def test_in_parts(self):
        order = self.make_order(self.chair, 200, confirm=True)
        self.hand_over(order, "pickup", 120)
        self.assertTrue(order.pan_can_pickup and order.pan_can_return)
        self.assertEqual(order.pan_rental_status, "pickup")
        self.hand_over(order, "pickup")
        self.hand_over(order, "return", 190)
        self.assertEqual(order.order_line.pan_qty_out, 10)
        self.assertEqual(order.pan_rental_status, "return")
        self.hand_over(order, "return")
        self.assertEqual(order.pan_rental_status, "returned")
        self.assertEqual(order.pan_handover_count, 4)

    def test_invoiced_on_what_was_picked_up(self):
        self.drill.invoice_policy = "delivery"
        order = self.make_order(quantity=2, confirm=True)
        self.assertEqual(order.invoice_status, "no")
        self.hand_over(order, "pickup", 1)
        self.assertEqual(order.order_line.qty_to_invoice, 1)
        self.hand_over(order, "return")
        self.assertEqual(order.order_line.qty_to_invoice, 1)

    def test_too_many(self):
        order = self.make_order(quantity=2, confirm=True)
        with self.assertRaisesRegex(UserError, "2 to pick up"):
            self.hand_over(order, "pickup", 3)
        self.hand_over(order, "pickup", 1)
        with self.assertRaisesRegex(UserError, "1 are away"):
            self.hand_over(order, "return", 2)
        for wrong in (0, -1):
            with self.assertRaises(UserError):
                self.hand_over(order, "return", wrong)

    def test_only_a_confirmed_order(self):
        order = self.make_order()
        with self.assertRaises(UserError):
            order._pan_hand_over("pickup", [(order.order_line, 1, {})])

    def test_old_screen(self):
        """Two colleagues open the same pick-up; the second one saves after the first."""
        order = self.make_order(self.chair, 200, confirm=True)
        action = order.action_pan_pickup()
        model = self.env[action["res_model"]].with_context(**action["context"])
        first, second = (Form(model).save() for __ in range(2))
        first.line_ids.quantity = 50
        second.line_ids.quantity = 50
        first.action_apply()
        with self.assertRaisesRegex(UserError, "Somebody else"):
            second.action_apply()
        self.assertEqual(order.order_line.qty_delivered, 50)

    def test_undo(self):
        order = self.make_order(quantity=2, confirm=True)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return", 1)
        back, out = self.env["pan.rental.handover"].search(
            [("order_id", "=", order.id)]
        )
        with self.assertRaisesRegex(UserError, "undo the return first"):
            out.action_undo()
        back.action_undo()
        self.assertEqual(order.order_line.pan_qty_out, 2)
        with self.assertRaisesRegex(UserError, "already"):
            back.action_undo()
        out.action_undo()
        self.assertEqual(order.pan_rental_status, "pickup")
        self.assertEqual(order.order_line.qty_delivered, 0)
        self.assertEqual(out.undone_by_id, self.env.user)
        order.action_cancel()

    def promised_twice(self, kind):
        """Both drills are with a customer (or back again), and promised to somebody else as well."""
        order = self.make_order(quantity=2, confirm=True)
        now = fields.Datetime.now()
        order.write({"pan_rental_start": now - DAY, "pan_rental_stop": now + 5 * DAY})
        self.hand_over(order, "pickup")
        if kind == "return":
            self.hand_over(order, "return")
        else:
            self.drill.pan_rental_pieces = 4
        self.make_order(quantity=2, start=now, days=2, confirm=True)
        self.drill.pan_rental_pieces = 2
        return order, self.env["pan.rental.handover"].search(
            [("order_id", "=", order.id), ("kind", "=", kind)]
        )

    def test_undo_a_return_that_is_promised_again(self):
        order, handover = self.promised_twice("return")
        other = self.env["sale.order"].search([("company_id", "=", self.company.id)])
        other -= order
        action = handover.action_undo()
        self.assertIn(other.name, action["params"]["message"])
        self.assertTrue(other.pan_is_short)
        self.assertEqual(order.order_line.pan_qty_out, 2)
        self.assertEqual(order.pan_rental_status, "return")

    def test_undo_a_pickup_of_a_short_order(self):
        order, handover = self.promised_twice("pickup")
        handover.action_undo()
        self.assertEqual(order.pan_rental_status, "pickup")
        self.assertTrue(order.pan_is_short)

    def late_order(self, ago, quantity=1):
        self.drill.write({"pan_late_price_day": 15, "pan_late_price_hour": 4})
        order = self.make_order(quantity=quantity, confirm=True)
        self.make_past(order, ago=ago)
        self.hand_over(order, "pickup", date=order.pan_rental_start)
        return order

    def test_late(self):
        order = self.late_order(timedelta(hours=26, minutes=30), 2)
        action = order.action_pan_return()
        wizard = Form(self.env[action["res_model"]].with_context(**action["context"]))
        self.assertEqual(wizard.late_costs, 54)
        self.assertIn("1 day, 2 hours", wizard.late_time)
        wizard.save().action_apply()
        line, late = order.order_line
        self.assertEqual((late.price_unit, late.product_uom_qty), (27, 2))
        self.assertIn("Drill", late.name)
        self.assertEqual(order.amount_untaxed, 20 + 54)
        self.assertEqual(order.invoice_status, "to invoice")
        self.assertEqual(self.company.pan_rental_cost_product_id, late.product_id)

    def test_late_only_what_comes_back(self):
        order = self.late_order(timedelta(hours=26), 2)
        self.hand_over(order, "return", 1)
        self.assertEqual(order.order_line[1].product_uom_qty, 1)

    def test_not_charged(self):
        order = self.late_order(timedelta(hours=26))
        self.hand_over(order, "return", charge=False)
        self.assertEqual(len(order.order_line), 1)

    def test_within_the_margin(self):
        order = self.late_order(timedelta(minutes=30))
        self.hand_over(order, "return")
        self.assertEqual(len(order.order_line), 1)

    def test_undo_of_a_late_return_takes_its_costs_along(self):
        order = self.late_order(timedelta(hours=26))
        self.hand_over(order, "return")
        self.env["pan.rental.handover"].search(
            [("order_id", "=", order.id), ("kind", "=", "return")]
        ).action_undo()
        self.assertEqual(order.amount_untaxed, 10)
        # The same line again, and charged once.
        self.hand_over(order, "return")
        self.assertEqual(len(order.order_line), 2)
        self.assertEqual(order.amount_untaxed, 33)

    def test_date_of_the_return(self):
        """It was in the box yesterday evening, in time."""
        order = self.late_order(DAY)
        with self.assertRaisesRegex(UserError, "before the pick-up"):
            self.hand_over(order, "return", date=order.pan_rental_start - DAY)
        with self.assertRaisesRegex(UserError, "future"):
            self.hand_over(order, "return", date=fields.Datetime.now() + DAY)
        self.hand_over(order, "return", date=order.pan_rental_stop)
        self.assertEqual(len(order.order_line), 1)
        self.assertEqual(
            order.order_line.pan_handover_ids.sorted("date")[-1].date,
            order.pan_rental_stop,
        )

    def test_after_the_pickup(self):
        order = self.make_order(quantity=2, confirm=True)
        self.hand_over(order, "pickup")
        with self.assertRaisesRegex(UserError, "picked up"):
            order.action_cancel()
        with self.assertRaisesRegex(UserError, "picked up"), self.env.cr.savepoint():
            order.pan_rental_start = self.start + DAY
        with self.assertRaisesRegex(UserError, "picked up"):
            order.order_line.product_uom_qty = 1
        with self.assertRaises(UserError):
            order.order_line.product_id = self.chair

    def test_five_of_a_dozen(self):
        self.chair.write({"pan_late_price_day": 3})
        order = self.make_order(self.chair, 1)
        order.order_line.product_uom_id = self.env.ref("uom.product_uom_dozen")
        order.action_confirm()
        self.make_past(order, ago=timedelta(hours=23, minutes=59))
        line = order.order_line
        wizard = Form(
            self.env["pan.rental.handover.wizard"].with_context(
                **order.action_pan_pickup()["context"]
            )
        )
        row = wizard.save().line_ids
        self.assertEqual((row.there, row.product_uom_id), (12, self.chair.uom_id))
        self.hand_over(order, "pickup", 5, date=order.pan_rental_start)
        self.assertEqual((line._pan_get_out(), line._pan_get_waiting()), (5, 7))
        self.assertEqual(line.qty_delivered, 0.42)
        self.assertEqual(
            self.free(self.chair, order.pan_rental_stop - timedelta(hours=1), days=1),
            188,
        )
        with self.assertRaisesRegex(UserError, "7 to pick up"):
            order._pan_hand_over("pickup", [(line, 8, {})])
        self.hand_over(order, "return")
        late = order.order_line - line
        self.assertEqual((late.product_uom_qty, late.price_unit), (5, 3))
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertEqual((line.qty_delivered, line.pan_qty_returned), (1, 1))
        self.assertEqual((line.pan_qty_out, order.pan_rental_status), (0, "returned"))

    def test_too_early(self):
        """Tomorrow's drills are on the shelf, but somebody else has them the days before."""
        self.make_order(quantity=2, confirm=True)
        order = self.make_order(start=self.start + 5 * DAY, confirm=True)
        with self.assertRaisesRegex(UserError, "before the period"):
            self.hand_over(order, "pickup")

    def test_nobody_writes_them_by_hand(self):
        order = self.make_order(confirm=True)
        self.hand_over(order, "pickup")
        manager = self.salesman("boss", "sales_team.group_sale_manager")
        handover = order.order_line.pan_handover_ids.with_user(manager)
        with self.assertRaises(AccessError):
            handover.write({"quantity": 5})
        with self.assertRaises(AccessError):
            handover.unlink()
        with self.assertRaises(AccessError):
            handover.copy()

    def test_salesperson_does_it_all(self):
        user = self.salesman("counter")
        self.drill.write({"pan_late_price_day": 15})
        order = self.make_order(user_id=user.id)
        order.with_user(user).action_confirm()
        self.make_past(order, ago=2 * DAY)
        self.env = self.env(user=user)
        order = order.with_env(self.env)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return", date=fields.Datetime.now())
        self.assertEqual(len(order.order_line), 2)
        self.assertEqual(order.order_line.pan_handover_ids.user_id, user)
        self.env["pan.rental.handover"].search(
            [("order_id", "=", order.id)], limit=1
        ).action_undo()
        self.assertEqual(order.amount_untaxed, 10)

    def lose(self, order, quantity=1, price=None):
        """In the Return dialog: these do not come back."""
        wizard = Form(
            self.env["pan.rental.handover.wizard"].with_context(
                **order.action_pan_return()["context"]
            )
        )
        with wizard.line_ids.edit(0) as row:
            row.lost = quantity
            if price is not None:
                row.lost_price = price
        wizard.save().action_apply()

    def test_not_coming_back(self):
        self.drill.lst_price = 120
        order = self.make_order(quantity=2, confirm=True)
        self.hand_over(order, "pickup")
        self.lose(order)
        line, lost = order.order_line
        self.assertEqual((line.pan_qty_returned, line.pan_qty_lost), (1, 1))
        self.assertEqual(order.pan_rental_status, "returned")
        self.assertEqual((lost.product_uom_qty, lost.price_unit), (1, 120))
        self.assertIn("Drill", lost.name)
        self.assertEqual(self.drill.pan_rental_pieces, 1)
        self.assertEqual(self.free(self.drill), 1)
        self.assertEqual(self.free(self.drill, order=order), 1)
        handover = line.pan_handover_ids.filtered(lambda h: h.kind == "lost")
        handover.action_undo()
        self.assertEqual(order.pan_rental_status, "return")
        self.assertEqual(self.drill.pan_rental_pieces, 2)
        self.assertEqual(order.order_line, line)

    def test_the_last_one_does_not_come_back(self):
        """No pieces left is not the same as pieces nobody counts."""
        ladder = self.make_product("Ladder", {self.day: 1}, pieces=1)
        order = self.make_order(ladder, confirm=True)
        self.hand_over(order, "pickup")
        self.lose(order, price=0)
        self.assertEqual(len(order.order_line), 1)
        self.assertEqual(self.free(ladder), 0)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.make_order(ladder, confirm=True)
        ladder.pan_rental_pieces = 3
        self.assertEqual(self.free(ladder), 3)
        ladder.pan_rental_pieces = 0
        self.assertIsNone(self.free(ladder))

    def test_more_lost_than_there_are(self):
        order = self.make_order(quantity=2, confirm=True)
        self.hand_over(order, "pickup")
        with self.assertRaisesRegex(UserError, "2 are away"):
            self.lose(order, 3)
        with self.assertRaises(UserError):
            self.lose(order, -1)

    def test_not_counted_and_lost(self):
        product = self.make_product("Rope", {self.day: 1})
        order = self.make_order(product, confirm=True)
        self.hand_over(order, "pickup")
        self.lose(order)
        self.assertIsNone(self.free(product))
