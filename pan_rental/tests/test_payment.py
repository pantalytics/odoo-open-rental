# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.addons.payment.tests.common import PaymentCommon
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import RentalCase


@tagged("post_install", "-at_install")
class TestPayment(PaymentCommon, RentalCase):
    def pay(self, order, state=None):
        tx = self._create_transaction(
            "redirect",
            reference=f"{order.name}-{state}",
            sale_order_ids=[(6, 0, order.ids)],
            amount=order.amount_total,
            currency_id=order.currency_id.id,
            partner_id=order.partner_id.id,
        )
        if state:
            getattr(tx, f"_set_{state}")(*(["Refused"] if state == "error" else []))
            tx._post_process()
        return tx

    def test_paying_holds(self):
        first, second = self.make_order(quantity=2), self.make_order()
        self.pay(first)
        self.assertGreater(first.pan_hold_until, fields.Datetime.now())
        with self.assertRaisesRegex(UserError, "0 free"):
            self.pay(second)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            second.action_confirm()
        # Half an hour later nobody paid.
        first.pan_hold_until = fields.Datetime.now() - timedelta(minutes=1)
        second.action_confirm()

    def test_changing_the_cart_drops_the_hold(self):
        order = self.make_order(quantity=1)
        self.pay(order)
        order.order_line.product_uom_qty = 2
        self.assertFalse(order.pan_hold_until)

    @mute_logger("odoo.addons.payment.models.payment_transaction")
    def test_paid(self):
        order = self.make_order()
        self.pay(order, "done")
        self.assertEqual(order.state, "sale")

    @mute_logger("odoo.addons.payment.models.payment_transaction")
    def test_transfer_under_way(self):
        order = self.make_order(quantity=2)
        self.pay(order, "pending")
        self.assertGreater(
            order.pan_hold_until, fields.Datetime.now() + timedelta(days=6)
        )

    @mute_logger("odoo.addons.payment.models.payment_transaction")
    def test_payment_failed(self):
        order = self.make_order(quantity=2)
        self.pay(order, "canceled")
        self.assertFalse(order.pan_hold_until)

    @mute_logger("odoo.addons.payment.models.payment_transaction")
    def test_second_payment_failed(self):
        """A transfer is under way, and a card is refused: the goods still wait for the transfer."""
        order = self.make_order(quantity=2)
        first = self.pay(order, "pending")
        until = order.pan_hold_until
        self.pay(order, "error")
        self.assertEqual(order.pan_hold_until, until)
        first._set_canceled()
        first._post_process()
        self.assertFalse(order.pan_hold_until)

    @mute_logger("odoo.addons.payment.models.payment_transaction")
    def test_paid_but_gone(self):
        order = self.make_order(quantity=2)
        tx = self.pay(order)
        order.pan_hold_until = False
        self.make_order(confirm=True)
        tx._set_done()
        tx._post_process()
        self.assertEqual(tx.state, "done")
        self.assertIn(order.state, ("draft", "sent"))
        self.assertIn("free", order.activity_ids.summary)
