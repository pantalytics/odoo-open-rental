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

    def held(self, order):
        """As somebody sees it who opens the order now."""
        order.invalidate_recordset()
        return order.pan_deposit_held

    def make_down_account(self):
        return self.env["account.account"].create(
            {
                "name": "Down payments",
                "code": f"2{self.company.id}97",
                "account_type": "liability_current",
                "company_ids": [Command.set(self.company.ids)],
            }
        )

    def finish(self, order):
        """The last invoice, everything back, the deposit back: the rent is income and nothing else."""
        self.pay(order.invoice_ids.filtered("amount_residual"))
        last = order._create_invoices(final=True)
        last.action_post()
        self.assertAlmostEqual(self.booked(order), 60)
        self.assertAlmostEqual(self.income(order), 9)
        self.assertAlmostEqual(
            sum(order.invoice_ids.mapped("amount_total_signed")), 70.89
        )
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

    def test_second_down_payment(self):
        """The rent that an earlier one took is not income once more; a cancelled or credited one took nothing."""
        for method, amount in (("percentage", 50), ("fixed", 50.89)):
            order = self.make_order(self.chair, 3, confirm=True)
            first = self.down(order, method, amount)
            second = self.down(order, "fixed", 70.89 - first.amount_total)
            self.assertAlmostEqual(self.booked(order), 60)
            self.assertAlmostEqual(self.income(order), 9)
            self.assertAlmostEqual(first.amount_tax + second.amount_tax, 1.89)
            second._reverse_moves([{"date": second.date}])._post()
            third = self.down(order, "fixed", 40)
            self.assertAlmostEqual(third.amount_total, 40)
            self.assertAlmostEqual(self.income(order), 9)
            self.assertAlmostEqual(self.booked(order), first.amount_total + 40 - 10.89)
            self.finish(order)

    def test_account_for_down_payments(self):
        """The rent goes there, and what is held to the account for deposits."""
        self.company.downpayment_account_id = self.make_down_account()
        order = self.make_order(self.chair, 3, confirm=True)
        self.down(order, "fixed", 50.89)
        self.assertAlmostEqual(self.booked(order), 40)
        self.assertAlmostEqual(self.income(order), 0)
        self.finish(order)

    def test_from_another_company(self):
        """Somebody works in one company on the order of the other."""
        order = self.make_order(self.chair, 3, confirm=True)
        main = self.env.ref("base.main_company")
        self.env.user.company_ids |= main
        both = (main | self.company).ids
        self.env = self.env(context={**self.env.context, "allowed_company_ids": both})
        move = self.down(order.with_env(self.env), "fixed", 50.89)
        self.assertEqual(move.company_id, self.company)
        self.assertAlmostEqual(self.booked(order), 40)

    def test_deposit_of_nothing(self):
        """What the customer pays is on the invoice, also when there is nothing to hold any more."""
        order = self.make_order(self.chair, 3, confirm=True)
        self.deposit(order).product_uom_qty = 0
        self.assertAlmostEqual(self.down(order, "fixed", 50).amount_total, 50)

    def test_held_by_a_down_payment(self):
        """It is known that it is held, also when the order never gets another invoice."""
        order = self.make_order(self.chair, 3, confirm=True)
        down = self.down(order, "fixed", 50.89)
        self.assertAlmostEqual(self.held(order), 0)
        self.pay(down)
        self.assertAlmostEqual(self.held(order), 40)
        order._action_cancel()
        self.assertAlmostEqual(self.held(order), 40)
        with self.refused(UserError, "deposit on an invoice"):
            order.unlink()
        down._reverse_moves([{"date": down.date}])._post()
        self.assertAlmostEqual(self.held(order), 0)
        self.assertAlmostEqual(self.booked(order), 0)
        order.unlink()

    def test_cent_of_the_rent(self):
        """Tax in the price, rounded over the whole invoice: the cent that is over is not put on the deposit."""
        self.company.tax_calculation_rounding_method = "round_globally"
        self.tax.price_include_override = "tax_included"
        self.napkin.taxes_id = self.tax.copy({"name": "9%", "amount": 9})
        for price in (0.77, 1.13, 7.77, 12.35):
            self.chair.pan_rental_price_ids.price = price
            self.napkin.list_price = price
            order = self.make_order(self.chair, 3)
            order.order_line = [
                Command.create({"product_id": self.napkin.id, "product_uom_qty": 1}),
                Command.create({"product_id": self.napkin.id, "product_uom_qty": 1}),
            ]
            order.action_confirm()
            self.down(order, "fixed", order.amount_total - 20)
            self.assertAlmostEqual(self.booked(order), 40)
            order._create_invoices(final=True).action_post()
            self.assertAlmostEqual(self.booked(order), 60)
            self.assertAlmostEqual(
                sum(order.invoice_ids.mapped("amount_total_signed")),
                order.amount_total,
            )

    def test_reports(self):
        order = self.make_order(self.chair, 3, confirm=True)
        self.down(order, "fixed", 50.89)
        self.env.flush_all()
        lines = self.env["account.invoice.report"].search(
            [("move_id", "in", order.invoice_ids.ids)]
        )
        self.assertAlmostEqual(sum(lines.mapped("price_subtotal")), 9)
        lines = self.env["sale.report"].search(
            [("order_reference", "=", f"sale.order,{order.id}")]
        )
        self.assertAlmostEqual(sum(lines.mapped("untaxed_amount_invoiced")), 9)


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
        self.pay_online(order, amount, "first")
        self.assertEqual(order.state, "sale")
        self.assertAlmostEqual(order.invoice_ids.amount_total, amount)
        self.assertAlmostEqual(self.booked(order), 0)
        # And the rest in parts too.
        self.pay_online(order, 40, "second")
        self.assertAlmostEqual(self.income(order), 9)
        self.assertAlmostEqual(self.booked(order), amount + 40 - 10.89)
        self.pay_online(order, 70.89 - 40 - amount, "third")
        self.assertAlmostEqual(self.income(order), 9)
        self.assertAlmostEqual(self.booked(order), 60)
        self.assertAlmostEqual(
            sum(order.invoice_ids.mapped("amount_total_signed")), 70.89
        )

    def pay_online(self, order, amount, reference):
        tx = self._create_transaction(
            "redirect",
            reference=reference,
            sale_order_ids=[Command.set(order.ids)],
            amount=amount,
            currency_id=order.currency_id.id,
            partner_id=order.partner_id.id,
        )
        tx._set_done()
        tx._post_process()
        # Without a journal entry of the provider they are left as drafts here.
        order.invoice_ids.filtered(lambda move: move.state == "draft").action_post()
