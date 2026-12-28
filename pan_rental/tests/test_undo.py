# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import DAY
from .deposit_common import DepositCase


@tagged("post_install", "-at_install")
class TestUndo(DepositCase):
    """Another period with one move of the hand, and back."""

    def move(self, order, days=2, start=0):
        """Gives how it was, and what brings it back."""
        before = order._pan_get_undo_state()
        order.write(
            {
                "pan_rental_start": order.pan_rental_start + start * DAY,
                "pan_rental_stop": order.pan_rental_stop + days * DAY,
            }
        )
        return before, order._pan_offer_undo(before)["token"]

    def test_a_price_typed_by_hand(self):
        order = self.make_order(self.drill, 1, confirm=True)
        order.order_line.price_unit = 7
        order.order_line.discount = 10
        before, token = self.move(order, days=7, start=7)
        order._pan_undo_move(token)
        self.assertEqual(order._pan_get_undo_state(), before)
        self.assertEqual(order.order_line.price_unit, 7)

    def test_after_the_invoice(self):
        """The line for the difference came with the move and goes with it; one that was there is as it was."""
        order = self.make_order(self.drill, 1, days=1, confirm=True)
        self.invoice(order)
        before, token = self.move(order)
        self.assertEqual(len(order.order_line), 2)
        order._pan_undo_move(token)
        self.assertEqual(len(order.order_line), 1)
        self.assertEqual(order._pan_get_undo_state(), before)
        self.move(order, days=1)
        before, token = self.move(order, days=1)
        self.assertEqual(order.order_line[1].price_unit, 20)
        order._pan_undo_move(token)
        self.assertEqual(order.order_line[1].price_unit, 10)
        self.assertEqual(order._pan_get_undo_state(), before)

    def test_with_a_deposit(self):
        order = self.make_order(self.chair, 2, confirm=True)
        self.assertEqual(len(order.order_line), 2)
        before, token = self.move(order, days=4)
        order._pan_undo_move(token)
        self.assertEqual(order._pan_get_undo_state(), before)

    def test_a_salesperson(self):
        seller = self.salesman("seller")
        order = self.make_order(self.drill, 1, days=1, user_id=seller.id, confirm=True)
        self.invoice(order)
        mine = order.with_user(seller)
        before, token = self.move(mine)
        mine._pan_undo_move(token)
        self.assertEqual(order._pan_get_undo_state(), before)

    def test_somebody_changed_it_since(self):
        changes = {
            "price": lambda order: order.order_line.write({"price_unit": 3}),
            "period": lambda order: order.write(
                {"pan_rental_stop": order.pan_rental_stop + DAY}
            ),
            "line": lambda order: order.write(
                {"order_line": [(0, 0, {"product_id": self.napkin.id})]}
            ),
            "pickup": lambda order: self.hand_over(order, "pickup"),
            "invoice": self.invoice,
            "lock": lambda order: order.action_lock(),
        }
        for name, change in changes.items():
            with self.subTest(name):
                order = self.make_order(self.chair, 1, confirm=True)
                __, token = self.move(order)
                change(order)
                state = order._pan_get_undo_state()
                with (
                    self.assertRaisesRegex(UserError, "changed .* since"),
                    self.env.cr.savepoint(),
                ):
                    order._pan_undo_move(token)
                self.assertEqual(order._pan_get_undo_state(), state)

    def test_any_change_counts(self):
        """Also of what Undo does not look at."""
        order = self.make_order(self.chair, 1, confirm=True)
        __, token = self.move(order)
        self.env.cr.execute(
            "UPDATE sale_order SET write_date = write_date + interval '1 second' WHERE id = %s",
            order.ids,
        )
        with self.assertRaisesRegex(UserError, "changed .* since"):
            order._pan_undo_move(token)

    def test_promised_to_somebody_else_since(self):
        order = self.make_order(self.drill, 2, days=1, confirm=True)
        __, token = self.move(order, days=7, start=7)
        self.make_order(self.drill, 1, days=1, confirm=True)
        with self.assertRaisesRegex(UserError, "free"), self.env.cr.savepoint():
            order._pan_undo_move(token)
        self.assertEqual(order.pan_rental_start, self.start + 7 * DAY)

    def test_a_row_opens_the_order(self):
        line = self.make_order(self.drill).order_line
        action = line.action_pan_open_order()
        self.assertEqual(
            (action["res_model"], action["res_id"]), ("sale.order", line.order_id.id)
        )
        for view in ("rental_line_list", "rental_line_kanban"):
            arch = self.env.ref(f"pan_rental.{view}").arch
            self.assertIn('action="action_pan_open_order"', arch)
