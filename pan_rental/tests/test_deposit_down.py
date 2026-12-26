# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""A down payment on an order with a deposit: money that is held is never income, not for a week either."""

from odoo.addons.payment.tests.common import PaymentCommon
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged
from odoo.tools import mute_logger

from .deposit_common import DepositCase


class DownPaymentCase(DepositCase):
    """Three chairs: 9.00 rent and 60.00 deposit, with 21% on the rent 10.89."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tax = cls.env["account.tax"].create(
            {"name": "21%", "amount": 21, "company_id": cls.company.id}
        )
        # Otherwise the tax is on the account of the line.
        lines = (
            cls.tax.invoice_repartition_line_ids | cls.tax.refund_repartition_line_ids
        )
        lines.filtered(
            lambda line: line.repartition_type == "tax"
        ).account_id = cls.env["account.account"].create(
            {
                "name": "Tax",
                "code": f"2{cls.company.id}98",
                "account_type": "liability_current",
                "company_ids": [Command.set(cls.company.ids)],
            }
        )
        cls.chair.taxes_id = cls.tax

    def down(self, order, method, amount):
        name = "amount" if method == "percentage" else "fixed_amount"
        move = (
            self.env["sale.advance.payment.inv"]
            .create(
                {
                    "sale_order_ids": [Command.set(order.ids)],
                    "advance_payment_method": method,
                    name: amount,
                }
            )
            ._create_invoices(order)
        )
        move.action_post()
        return move

    def income(self, order):
        lines = order.invoice_ids.line_ids.filtered(
            lambda line: "income" in (line.account_id.account_type or "")
        )
        return -sum(lines.mapped("balance"))

    def finish(self, order):
        """The last invoice, everything back, the deposit back: the rent is income and nothing else."""
        self.pay(order.invoice_ids)
        last = order._create_invoices(final=True)
        last.action_post()
        self.assertAlmostEqual(self.booked(order), 60)
        self.assertAlmostEqual(self.income(order), 9)
        self.assertAlmostEqual(sum(order.invoice_ids.mapped("amount_total")), 70.89)
        self.pay(last)
        self.assertAlmostEqual(order.pan_deposit_held, 60)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertAlmostEqual(self.refund(order).amount_total, 60)
        self.assertAlmostEqual(self.booked(order), 0)
        self.assertAlmostEqual(self.income(order), 9)


@tagged("post_install", "-at_install")
class TestDownPayment(DownPaymentCase):
    def test_percent_is_of_the_rent(self):
        for tax in (self.tax, self.env["account.tax"]):
            self.chair.taxes_id = tax
            order = self.make_order(self.chair, 3, confirm=True)
            down = self.down(order, "percentage", 50)
            self.assertAlmostEqual(down.amount_untaxed, 4.5)
            self.assertAlmostEqual(self.income(order), 4.5)
            self.assertAlmostEqual(self.booked(order), 0)
        self.chair.taxes_id = self.tax
        order = self.make_order(self.chair, 3, confirm=True)
        self.down(order, "percentage", 50)
        self.finish(order)

    def test_amount_is_of_the_rent_first(self):
        order = self.make_order(self.chair, 3, confirm=True)
        down = self.down(order, "fixed", 6.05)
        self.assertAlmostEqual(down.amount_total, 6.05)
        self.assertAlmostEqual(self.income(order), 5)
        self.assertAlmostEqual(self.booked(order), 0)
        self.finish(order)

    def test_more_than_the_rent(self):
        order = self.make_order(self.chair, 3, confirm=True)
        down = self.down(order, "fixed", 50.89)
        self.assertAlmostEqual(down.amount_total, 50.89)
        self.assertAlmostEqual(down.amount_tax, 1.89)
        self.assertAlmostEqual(self.income(order), 9)
        self.assertAlmostEqual(self.booked(order), 40)
        self.finish(order)

    def test_nothing_but_a_deposit(self):
        self.chair.pan_rental_price_ids.price = 0
        order = self.make_order(self.chair, 3, confirm=True)
        with self.refused(UserError, "only a deposit"):
            self.down(order, "percentage", 50)

    def test_fewer_after_a_down_payment(self):
        """The last invoice is then a credit note, and still for a deposit that is held."""
        order = self.make_order(self.chair, 3, confirm=True)
        self.pay(self.down(order, "fixed", 70.89))
        order.order_line.filtered("pan_is_rental").product_uom_qty = 1
        last = order._create_invoices(final=True)
        last.action_post()
        self.assertEqual(last.move_type, "out_refund")
        self.assertAlmostEqual(self.booked(order), 20)
        self.assertAlmostEqual(order.pan_deposit_held, 20)
        self.assertAlmostEqual(order.pan_deposit_refunded, 0)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertAlmostEqual(self.refund(order).amount_total, 20)
        self.assertAlmostEqual(self.booked(order), 0)
        self.assertAlmostEqual(order.pan_deposit_held, 0)
        self.assertAlmostEqual(order.pan_deposit_refunded, 20)


@tagged("post_install", "-at_install")
class TestDownPaymentOnline(PaymentCommon, DownPaymentCase):
    @mute_logger("odoo.addons.payment.models.payment_transaction")
    def test_part_paid_online(self):
        self.env["ir.config_parameter"].sudo().set_param("sale.automatic_invoice", True)
        order = self.make_order(
            self.chair, 3, require_payment=True, prepayment_percent=0.5
        )
        amount = order._get_prepayment_required_amount()
        self.assertAlmostEqual(amount, 5.45, 1)
        order.prepayment_percent = 1
        self.assertAlmostEqual(order._get_prepayment_required_amount(), 70.89)
        order.prepayment_percent = 0.5
        tx = self._create_transaction(
            "redirect",
            sale_order_ids=[Command.set(order.ids)],
            amount=amount,
            currency_id=order.currency_id.id,
            partner_id=order.partner_id.id,
        )
        tx._set_done()
        tx._post_process()
        self.assertEqual(order.state, "sale")
        self.assertAlmostEqual(order.invoice_ids.amount_total, amount)
        self.assertAlmostEqual(self.booked(order), 0)
