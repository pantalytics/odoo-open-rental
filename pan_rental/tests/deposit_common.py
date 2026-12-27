# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import contextmanager

from odoo.fields import Command
from odoo.tests import Form

from .common import RentalCase


class DepositCase(RentalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.account = cls.make_account(cls.company)
        cls.company.pan_deposit_account_id = cls.account
        cls.chair.pan_deposit = 20

    @classmethod
    def make_account(cls, company, account_type="liability_current"):
        return cls.env["account.account"].create(
            {
                "name": "Deposits of customers",
                "code": f"2{company.id}99",
                "account_type": account_type,
                "reconcile": True,
                "company_ids": [Command.set(company.ids)],
            }
        )

    def deposit(self, order):
        return order.order_line.filtered(lambda line: line.pan_cost_kind == "deposit")

    def make_paid(self, quantity=3, pay=True, **vals):
        """Confirmed, invoiced, paid, and everything with the customer."""
        order = self.make_order(self.chair, quantity, confirm=True, **vals)
        invoice = self.invoice(order)
        if pay:
            self.pay(invoice)
        self.hand_over(order, "pickup")
        return order

    def pay(self, invoice):
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({})._create_payments()

    def refund(self, order, post=True, **vals):
        action = order.action_pan_refund_deposit()
        wizard = Form(self.env[action["res_model"]].with_context(**action["context"]))
        for name, value in vals.items():
            wizard[name] = value
        action = wizard.save().action_apply()
        move = self.env["account.move"].browse(action["res_id"])
        if post:
            move.action_post()
        return move

    @contextmanager
    def refused(self, error, text):
        """Refused with these words, and nothing of it stays."""
        with self.assertRaises(error) as caught:
            yield caught
        self.assertIn(text, str(caught.exception))

    def booked(self, order, company=None):
        """What is on the account for deposits because of this order, in the currency of the company."""
        lines = self.env["account.move.line"].search(
            [
                (
                    "account_id",
                    "=",
                    (company or self.company).pan_deposit_account_id.id,
                ),
                ("move_id", "in", order.invoice_ids.ids),
                ("parent_state", "=", "posted"),
            ]
        )
        return -sum(lines.mapped("balance"))
