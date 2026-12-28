# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""The deposit in a database with an accounting app: a payment makes no entry there until the bank reports it."""

from unittest.mock import patch

from odoo.tests import tagged

from .test_deposit_refund import TestDepositRefund


@tagged("post_install", "-at_install")
class TestDepositInPayment(TestDepositRefund):
    """All of it again."""

    allow_inherited_tests_method = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.startClassPatcher(
            patch.object(
                cls.env.registry["account.move"],
                "_get_invoice_in_payment_state",
                lambda move: "in_payment",
            )
        )

    def test_paid_and_not_reported(self):
        order = self.make_paid()
        invoice = order.invoice_ids
        self.assertEqual(invoice.payment_state, "in_payment")
        self.assertEqual(invoice.amount_residual, invoice.amount_total)
        self.assertEqual(invoice._pan_get_unpaid(), 0)
        self.assertEqual(order.pan_deposit_held, 60)
        self.hand_over(order, "return")
        # The credit note is for the customer, not for the invoice that they paid.
        credit = self.refund(order)
        self.assertEqual(credit.amount_residual, 60)
        self.assertEqual(invoice.amount_residual, invoice.amount_total)

    def test_one_payment_for_more_invoices(self):
        orders = self.make_paid(pay=False) + self.make_paid(pay=False)
        invoices = orders.invoice_ids
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoices.ids
        ).create({"group_payment": True})._create_payments()
        payment = invoices.matched_payment_ids
        self.assertEqual(len(payment), 1)
        payment.amount -= 10
        self.assertEqual(
            [invoice._pan_get_unpaid() for invoice in invoices.sorted("id")], [0, 10]
        )
