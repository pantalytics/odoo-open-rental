# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import DAY, RentalCase


@tagged("post_install", "-at_install")
class TestLonger(RentalCase):
    """Another period before and after the invoice, and when the invoice goes away again."""

    def test_longer_before_the_invoice(self):
        order = self.make_order(confirm=True)
        order.pan_rental_stop = self.start + 6 * DAY
        self.assertEqual(order.amount_untaxed, 50)

    def test_longer_after_the_invoice(self):
        order = self.make_order(quantity=2, days=2, confirm=True)
        self.invoice(order)
        order.pan_rental_stop = self.start + 3 * DAY
        line, longer = order.order_line
        self.assertEqual(line.price_unit, 20)
        self.assertEqual((longer.price_unit, longer.product_uom_qty), (10, 2))
        self.assertIn("Drill", longer.name)
        self.assertEqual(order.amount_untaxed, 60)
        # Again: the same line, not a second one.
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [20, 20])
        # And back: nothing extra.
        order.pan_rental_stop = self.start + 2 * DAY
        self.assertEqual(order.amount_untaxed, 40)
        # Invoiced as well, then longer: only what is new.
        order.pan_rental_stop = self.start + 3 * DAY
        self.invoice(order)
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [20, 10, 10])
        self.assertEqual(self.invoice(order).amount_untaxed, 20)

    def test_shorter_after_the_invoice(self):
        order = self.make_order(confirm=True)
        self.invoice(order)
        order.pan_rental_stop = self.start + DAY
        self.assertEqual(order.amount_untaxed, 30)
        self.assertIn("invoiced already", order.message_ids[0].body)

    def test_credited_and_then_longer(self):
        order = self.make_order(days=2, confirm=True)
        invoice = self.invoice(order)
        order.pan_rental_stop = self.start + 3 * DAY
        invoice._reverse_moves(cancel=True)
        self.env.flush_all()
        self.assertEqual(order.order_line.mapped("price_unit"), [30, 0])
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [40, 0])
        self.assertEqual(self.invoice(order).amount_untaxed, 40)
        order.pan_rental_stop = self.start + 6 * DAY
        self.assertEqual(order.amount_untaxed, 50)

    def test_draft_invoice_thrown_away(self):
        order = self.make_order(days=2, confirm=True)
        invoice = order._create_invoices()
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [20, 20])
        invoice.unlink()
        self.assertEqual(order.order_line.mapped("price_unit"), [40, 0])
        order.action_update_prices()
        self.assertEqual(order.amount_untaxed, 40)
        order.pan_rental_stop = self.start + 3 * DAY
        self.assertEqual(order.amount_untaxed, 30)

    def test_shorter_and_then_credited(self):
        order = self.make_order(days=4, confirm=True)
        invoice = self.invoice(order)
        order.pan_rental_stop = self.start + 2 * DAY
        self.assertEqual(order.amount_untaxed, 40)
        invoice._reverse_moves(cancel=True)
        self.env.flush_all()
        self.assertEqual(order.amount_untaxed, 20)
        self.assertEqual(self.invoice(order).amount_untaxed, 20)

    def test_agreed_price_stays_when_a_draft_is_thrown_away(self):
        """Without another period there is nothing to work out again, whatever the product costs today."""
        order = self.make_order(days=2, confirm=True)
        self.drill.product_tmpl_id.pan_rental_price_ids.price = 99
        order._create_invoices().unlink()
        self.assertEqual(order.amount_untaxed, 20)

    def test_credit_note_that_is_thrown_away(self):
        order = self.make_order(days=2, confirm=True)
        invoice = self.invoice(order)
        order.pan_rental_stop = self.start + 3 * DAY
        credit = invoice._reverse_moves()
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [20, 20])
        credit.unlink()
        self.assertEqual(order.order_line.mapped("price_unit"), [20, 20])
        self.assertEqual(self.invoice(order).amount_untaxed, 20)

    def test_longer_was_invoiced_apart_and_the_first_credited(self):
        order = self.make_order(days=2, confirm=True)
        first = self.invoice(order)
        order.pan_rental_stop = self.start + 3 * DAY
        second = self.invoice(order)
        first._reverse_moves(cancel=True)
        self.env.flush_all()
        self.assertEqual(order.order_line.mapped("price_unit"), [20, 10])
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [30, 10])
        second._reverse_moves(cancel=True)
        self.env.flush_all()
        self.assertEqual(order.order_line.mapped("price_unit"), [40, 0])

    def test_credited_on_a_locked_order(self):
        order = self.make_order(days=2, confirm=True)
        invoice = self.invoice(order)
        order.pan_rental_stop = self.start + 3 * DAY
        order.action_lock()
        invoice._reverse_moves(cancel=True)
        self.env.flush_all()
        self.assertEqual(order.amount_untaxed, 30)
        order.action_unlock()
        self.assertEqual(order.order_line.mapped("price_unit"), [30, 0])

    def manual(self):
        """Two days at 10, for 15, and a day more before the invoice."""
        order = self.make_order(days=2)
        order.order_line.price_unit = 15
        order.action_confirm()
        order.pan_rental_stop = self.start + 3 * DAY
        self.assertEqual(order.amount_untaxed, 15)
        return order, self.invoice(order)

    def test_longer_with_a_price_typed_by_hand(self):
        order, invoice = self.manual()
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [15, 10])
        order.pan_rental_stop = self.start + 2 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [15, 0])
        order.pan_rental_stop = self.start + 4 * DAY
        # What was typed stays, and so does what was agreed for the extra day.
        invoice._reverse_moves(cancel=True)
        self.env.flush_all()
        self.assertEqual(order.order_line.mapped("price_unit"), [15, 10])
        order.pan_rental_stop = self.start + 3 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [15, 0])
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(self.invoice(order).amount_untaxed, 25)

    def test_update_prices_over_a_price_typed_by_hand(self):
        order, invoice = self.manual()
        order.pan_rental_stop = self.start + 4 * DAY
        invoice._reverse_moves(cancel=True)
        self.env.flush_all()
        order.action_update_prices()
        self.assertEqual(order.order_line.mapped("price_unit"), [40, 0])

    def test_more_pieces_after_a_longer_rental(self):
        order = self.make_order(days=2, confirm=True)
        self.invoice(order)
        order.pan_rental_stop = self.start + 3 * DAY
        order.order_line[0].product_uom_qty = 2
        self.assertEqual(order.amount_untaxed, 60)
