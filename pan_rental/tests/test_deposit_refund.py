# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""Giving the deposit back: once, and never more than there is."""

from odoo import fields
from odoo.exceptions import (
    AccessError,
    RedirectWarning,
    UserError,
)
from odoo.fields import Command
from odoo.tests import Form, tagged

from .common import DAY
from .deposit_common import DepositCase


@tagged("post_install", "-at_install")
class TestDepositRefund(DepositCase):
    def test_whole(self):
        order = self.make_paid()
        self.assertEqual((order.pan_deposit_held, order.pan_deposit_refunded), (60, 0))
        self.assertFalse(order.pan_has_refund)
        self.hand_over(order, "return")
        self.assertTrue(order.pan_has_refund)
        move = self.refund(order)
        self.assertEqual((move.move_type, move.amount_total), ("out_refund", 60))
        self.assertEqual(move.reversed_entry_id, order.invoice_ids - move)
        self.assertEqual((order.pan_deposit_held, order.pan_deposit_refunded), (0, 60))
        self.assertEqual(self.booked(order), 0)
        self.assertFalse(order.pan_has_refund)
        self.assertEqual(order.invoice_status, "invoiced")

    def test_not_before_it_is_back(self):
        order = self.make_paid()
        with self.refused(UserError, "no deposit to refund"):
            self.refund(order)

    def test_twice(self):
        """Two dialogs open, or two clicks; also while the first is a draft."""
        order = self.make_paid()
        self.hand_over(order, "return")
        dialogs = [
            self.env["pan.rental.deposit.wizard"].create({"order_id": order.id})
            for __ in range(2)
        ]
        dialogs[0].action_apply()
        with self.refused(UserError, "no deposit to refund"):
            dialogs[1].action_apply()
        with self.assertRaises(UserError):
            order._create_invoices(final=True)

    def test_part_by_part(self):
        order = self.make_paid()
        self.hand_over(order, "return", 1)
        self.assertEqual(self.refund(order).amount_total, 20)
        self.assertEqual(order.pan_deposit_held, 40)
        self.assertFalse(order.pan_has_refund)
        self.hand_over(order, "return", 2)
        self.assertEqual(self.refund(order).amount_total, 40)
        self.assertEqual(self.booked(order), 0)

    def test_return_undone(self):
        """Refunded and then it did not come back after all: the customer pays the deposit again."""
        order = self.make_paid()
        self.hand_over(order, "return")
        self.refund(order)
        order.order_line.pan_handover_ids.filtered(
            lambda handover: handover.kind == "return"
        ).action_undo()
        self.assertFalse(order.pan_has_refund)
        self.assertEqual(self.deposit(order).qty_to_invoice, 3)
        again = self.invoice(order)
        self.assertEqual(again.amount_total, 60)
        self.assertEqual(self.booked(order), 60)
        self.hand_over(order, "return")
        self.assertEqual(self.refund(order).amount_total, 60)
        self.assertEqual(self.booked(order), 0)

    def test_draft_thrown_away(self):
        order = self.make_paid()
        self.hand_over(order, "return")
        for throw in ("unlink", "button_cancel"):
            getattr(self.refund(order, post=False, keep=5), throw)()
            self.assertTrue(order.pan_has_refund, throw)
            self.assertEqual(len(order.order_line), 2, throw)
            self.assertEqual(order.amount_total, 69, throw)
        self.assertEqual(self.refund(order).amount_total, 60)

    def test_damage(self):
        order = self.make_paid()
        self.hand_over(order, "return")
        move = self.refund(order, keep=15, reason="Broken leg")
        self.assertEqual(move.amount_total, 45)
        self.assertIn("Broken leg", "".join(move.invoice_line_ids.mapped("name")))
        self.assertEqual(self.booked(order), 0)
        self.assertEqual((order.pan_deposit_held, order.pan_deposit_refunded), (0, 60))

    def test_keep_everything(self):
        order = self.make_paid()
        self.hand_over(order, "return")
        for keep in (61, -1):
            with self.refused(UserError, "not more"):
                self.refund(order, keep=keep)
        self.assertEqual(self.refund(order, keep=60).amount_total, 0)
        self.assertEqual(self.booked(order), 0)

    def test_damage_with_tax(self):
        """What is kept is what the customer pays, so with its tax."""
        first, second = self.env["account.tax"].create(
            [
                {
                    "name": f"21% {included}",
                    "amount": 21,
                    "price_include_override": included,
                    "company_id": self.company.id,
                }
                for included in ("tax_excluded", "tax_included")
            ]
        )
        for tax, amounts in (
            (first, (50, 15, 0.05, 33.33)),
            (second, (50, 15, 0.05, 33.33)),
            (first | second, (15, 33.33)),
        ):
            self.company._pan_get_cost_product().taxes_id = tax
            for keep in amounts:
                order = self.make_paid()
                self.hand_over(order, "return")
                self.assertAlmostEqual(
                    self.refund(order, keep=keep).amount_total, 60 - keep
                )
                self.assertEqual(self.booked(order), 0)

    def test_late_and_lost(self):
        """What the customer has to pay goes off what they get back, on one credit note."""
        self.chair.write({"pan_late_price_day": 2, "list_price": 7})
        order = self.make_order(self.chair, 3, confirm=True)
        self.make_past(order)
        self.pay(self.invoice(order))
        self.hand_over(order, "pickup")
        action = order.action_pan_return()
        wizard = Form(self.env[action["res_model"]].with_context(**action["context"]))
        with wizard.line_ids.edit(0) as line:
            line.lost = 1
        wizard.save().action_apply()
        dialog = self.env["pan.rental.deposit.wizard"].create({"order_id": order.id})
        costs = sum(
            order.order_line.filtered(
                lambda line: line.pan_cost_kind in ("late", "lost")
            ).mapped("price_total")
        )
        self.assertGreater(costs, 7)
        self.assertEqual((dialog.deposit, dialog.costs), (60, costs))
        self.assertEqual(dialog.refund, 60 - costs)
        self.assertEqual(self.refund(order).amount_total, 60 - costs)
        self.assertEqual(self.booked(order), 0)
        self.assertEqual(order.invoice_status, "invoiced")

    def test_costs_more_than_deposit(self):
        self.chair.list_price = 100
        order = self.make_paid()
        order._pan_hand_over("lost", [(order.order_line[0], 3, {})])
        order._pan_charge_lost(order.order_line[0], 3, 100)
        dialog = self.env["pan.rental.deposit.wizard"].create({"order_id": order.id})
        self.assertEqual((dialog.refund, dialog.to_pay), (0, 240))
        move = self.refund(order)
        self.assertEqual((move.move_type, move.amount_total), ("out_invoice", 240))
        self.assertEqual((order.pan_deposit_held, order.pan_deposit_refunded), (0, 60))
        self.assertEqual(self.booked(order), 0)

    def test_rounding(self):
        """A third at a time, and the last one takes exactly what is left."""
        for amount in (33.333, 0.335, 10.005):
            self.chair.pan_deposit = 1
            order = self.make_order(self.chair, 3)
            self.deposit(order).price_unit = amount
            order.action_confirm()
            self.pay(self.invoice(order))
            self.hand_over(order, "pickup")
            for __ in range(3):
                self.hand_over(order, "return", 1)
                self.refund(order)
            self.assertAlmostEqual(self.booked(order), 0, msg=amount)
            self.assertEqual(order.pan_deposit_held, 0, amount)
            self.assertFalse(order.pan_has_refund)

    def test_unpaid(self):
        """Nothing was paid, so nothing is held: the credit note goes off the invoice."""
        order = self.make_paid(pay=False)
        self.assertEqual(order.pan_deposit_held, 0)
        self.hand_over(order, "return")
        dialog = self.env["pan.rental.deposit.wizard"].create({"order_id": order.id})
        self.assertEqual((dialog.unpaid, dialog.refund, dialog.to_pay), (69, 0, 9))
        move = self.refund(order)
        self.assertEqual(move.amount_residual, 0)
        self.assertEqual((order.invoice_ids - move).amount_residual, 9)

    def test_not_invoiced(self):
        """Back before there was an invoice: then there is no deposit to pay either."""
        order = self.make_order(self.chair, 3, confirm=True)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return", 2)
        self.assertFalse(order.pan_has_refund)
        self.assertEqual(self.deposit(order).product_uom_qty, 1)
        self.hand_over(order, "return")
        self.assertEqual(self.invoice(order).amount_total, 9)

    def test_draft_invoice(self):
        """Not posted yet, so nobody paid it."""
        order = self.make_order(self.chair, 3, confirm=True)
        invoice = order._create_invoices()
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertFalse(order.pan_has_refund)
        invoice.unlink()
        self.assertEqual(self.deposit(order).product_uom_qty, 0)
        self.assertEqual(self.invoice(order).amount_total, 9)

    def test_fewer_and_more(self):
        order = self.make_order(self.chair, 3, confirm=True)
        self.pay(self.invoice(order))
        line = order.order_line[0]
        line.product_uom_qty = 2
        self.assertEqual(self.deposit(order).qty_to_invoice, 0)
        self.assertTrue(order.pan_has_refund)
        self.assertEqual(self.refund(order).amount_total, 20)
        line.product_uom_qty = 4
        self.assertEqual(self.deposit(order).qty_to_invoice, 2)
        order._create_invoices().action_post()
        self.assertEqual(self.booked(order), 80)

    def test_longer(self):
        """Another period is another price, and the same deposit."""
        order = self.make_paid()
        order.pan_rental_stop += 2 * DAY
        self.assertEqual(self.invoice(order).amount_total, 6)
        self.hand_over(order, "return")
        self.assertEqual(self.refund(order).amount_total, 60)

    def test_cancelled(self):
        order = self.make_order(self.chair, 3, confirm=True)
        self.pay(self.invoice(order))
        order._action_cancel()
        self.assertTrue(order.pan_has_refund)
        self.assertEqual(self.refund(order).amount_total, 60)
        self.assertFalse(order.pan_has_refund)
        self.assertEqual(self.booked(order), 0)
        with self.assertRaises(UserError):
            self.refund(order)
        order.action_draft()
        order.action_confirm()
        self.assertEqual(self.deposit(order).qty_to_invoice, 3)

    def test_locked(self):
        order = self.make_paid()
        order.action_lock()
        self.hand_over(order, "return", 1)
        self.assertEqual(self.refund(order).amount_total, 20)
        self.hand_over(order, "return", 2)
        self.assertEqual(self.refund(order).amount_total, 40)
        order.action_unlock()
        self.assertEqual(self.deposit(order).qty_to_invoice, 0)

    def test_credited_by_hand(self):
        """The whole invoice taken back with Odoo's own button: nothing is held any more."""
        order = self.make_paid()
        invoice = order.invoice_ids
        self.hand_over(order, "return")
        wizard = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=invoice.ids)
            .create({"journal_id": invoice.journal_id.id})
        )
        wizard.reverse_moves()
        wizard.new_move_ids.action_post()
        self.assertFalse(order.pan_has_refund)
        with self.refused(UserError, "no deposit to refund"):
            self.refund(order)
        # A new invoice does not ask a deposit for what is back.
        deposit = order.order_line.filtered(
            lambda line: line.pan_cost_kind == "deposit"
        )
        self.assertEqual((deposit.product_uom_qty, deposit.qty_to_invoice), (0, 0))

    def test_filter(self):
        orders = self.env["sale.order"]
        for back in (None, 1, 3):
            order = self.make_paid()
            if back:
                self.hand_over(order, "return", back)
            orders |= order
        done = self.make_paid()
        self.hand_over(done, "return")
        self.refund(done)
        cancelled = self.make_order(self.chair, 1, confirm=True)
        self.invoice(cancelled)
        cancelled._action_cancel()
        orders |= done | cancelled
        found = orders.search([("pan_has_refund", "=", True), ("id", "in", orders.ids)])
        self.assertEqual(found, orders.filtered("pan_has_refund"))
        self.assertEqual(len(found), 3)

    # ------------------------------------------------------------------------------------------------- others

    def test_another_currency(self):
        """Refunded at another rate: nothing stays behind on the account."""
        # A product of every company has its prices in the currency of the first one.
        self.chair.company_id = self.company
        dollar = self.env.ref("base.USD")
        dollar.active = True
        today = fields.Date.today()
        self.env["res.currency.rate"].create(
            [
                {
                    "currency_id": dollar.id,
                    "company_id": self.company.id,
                    "name": today - 10 * DAY,
                    "rate": 2,
                },
                {
                    "currency_id": dollar.id,
                    "company_id": self.company.id,
                    "name": today,
                    "rate": 4,
                },
            ]
        )
        pricelist = self.env["product.pricelist"].create(
            {"name": "USD", "currency_id": dollar.id, "company_id": self.company.id}
        )
        order = self.make_order(
            self.chair, 3, pricelist_id=pricelist.id, date_order=today - 5 * DAY
        )
        self.assertEqual(self.deposit(order).price_unit, 40)
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.invoice_date = today - 5 * DAY
        invoice.action_post()
        self.pay(invoice)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertEqual(self.refund(order).amount_total, 120)
        lines = self.env["account.move.line"].search(
            [("account_id", "=", self.account.id)]
        )
        self.assertAlmostEqual(sum(lines.mapped("balance")), 0)
        self.assertEqual(order.pan_deposit_held, 0)

    def test_two_companies(self):
        other = self.env["res.company"].create({"name": "Second"})
        self.env["account.chart.template"].try_loading(
            "generic_coa", company=other, install_demo=False
        )
        self.env.user.company_ids |= other
        first = self.make_paid()
        env = self.env(context={"allowed_company_ids": other.ids})
        order = env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "company_id": other.id,
                "pan_is_rental": True,
                "pan_rental_start": self.start,
                "pan_rental_stop": self.start + DAY,
                "order_line": [Command.create({"product_id": self.chair.id})],
            }
        )
        with self.refused(RedirectWarning, "Second has no Deposit Account"):
            order.action_confirm()
        other.pan_deposit_account_id = self.make_account(other)
        order.action_confirm()
        order._create_invoices().action_post()
        self.assertNotEqual(
            self.deposit(order).product_id, self.deposit(first).product_id
        )
        self.assertGreater(self.booked(order.with_env(self.env), other), 0)
        self.assertEqual(self.booked(first), 60)

    def test_rights(self):
        """Who may change the order may make the draft; posting is for who does the invoices."""
        order = self.make_paid()
        self.hand_over(order, "return")
        seller = self.salesman("deposit-seller")
        order.user_id = seller
        mine = order.with_user(seller)
        dialog = (
            self.env["pan.rental.deposit.wizard"]
            .with_user(seller)
            .create({"order_id": order.id})
        )
        self.assertEqual((dialog.deposit, dialog.refund), (60, 60))
        other = self.salesman("deposit-other")
        with self.assertRaises(AccessError):
            self.env["pan.rental.deposit.wizard"].with_user(other).create(
                {"order_id": order.id}
            )
        with self.assertRaises(AccessError):
            dialog.with_user(other).action_apply()
        dialog.action_apply()
        move = order.invoice_ids.filtered(lambda move: move.state == "draft")
        self.assertEqual(move.amount_total, 60)
        with self.assertRaises(AccessError):
            move.with_user(seller).action_post()
        back = mine.order_line.filtered(
            lambda line: line.pan_cost_kind == "deposit_back"
        )
        for vals in ({"product_uom_qty": -9}, {"price_unit": 999}):
            with self.refused(UserError, "Use Refund Deposit"):
                back.write(vals)
        with self.refused(UserError, "Use Refund Deposit"):
            mine.order_line[0].write({"pan_cost_kind": "deposit_back"})
        with self.refused(UserError, "Use Refund Deposit"):
            back.create(
                {
                    "order_id": order.id,
                    "product_id": back.product_id.id,
                    "product_uom_qty": -3,
                    "price_unit": 20,
                    "pan_cost_of_id": mine.order_line[0].id,
                    "pan_cost_kind": "deposit_back",
                }
            )

    def test_first_time_by_a_seller(self):
        """The product for deposits is made by who writes the first order, who may not make products."""
        seller = self.salesman("deposit-first")
        order = self.make_order(self.drill)
        self.assertFalse(self.company.pan_deposit_product_id)
        order.user_id = seller
        order.with_user(seller).order_line[0].product_id = self.chair
        self.assertTrue(self.company.pan_deposit_product_id)
        self.assertEqual(self.deposit(order).price_unit, 20)
