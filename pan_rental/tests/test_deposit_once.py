# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""What is held stays known, and goes back once, whatever somebody writes or deletes."""

from odoo.exceptions import UserError
from odoo.tests import tagged

from .deposit_common import DepositCase


@tagged("post_install", "-at_install")
class TestDepositOnce(DepositCase):
    def kind(self, order, kind):
        return order.order_line.filtered(lambda line: line.pan_cost_kind == kind)

    def test_what_a_line_is_stays(self):
        """A refund that is no refund any more could go back again."""
        order = self.make_paid()
        self.hand_over(order, "return")
        self.refund(order)
        seller = self.salesman("deposit-kind")
        other = self.make_order(self.chair, 1)
        (order | other).user_id = seller
        for kind in ("deposit_back", "deposit"):
            line = self.kind(order, kind).with_user(seller)
            for vals in (
                {"pan_cost_kind": False},
                {"pan_cost_kind": "late"},
                {"pan_cost_of_id": False},
                {"pan_cost_of_id": other.order_line[0].id},
                {"order_id": other.id},
            ):
                with self.refused(UserError, "stay with it"):
                    line.write(vals)
            # The same again, as a client does that sends everything, is no change.
            line.write(
                {
                    "pan_cost_kind": kind,
                    "pan_cost_of_id": line.pan_cost_of_id.id,
                    "order_id": order.id,
                }
            )
        rented = order.order_line.filtered("pan_is_rental").with_user(seller)
        with self.refused(UserError, "stay with it"):
            rented.order_id = other
        with self.refused(UserError, "stay with it"):
            rented.create(
                {
                    "order_id": other.id,
                    "product_id": self.kind(order, "deposit").product_id.id,
                    "price_unit": 20,
                    "pan_cost_of_id": rented.id,
                    "pan_cost_kind": "deposit",
                }
            )
        self.assertFalse(order.pan_has_refund)

    def test_refund_line_deleted(self):
        """Cancelled, refunded, a quotation again: without its line the deposit would go back twice."""
        order = self.make_order(self.chair, 3, confirm=True)
        self.pay(self.invoice(order))
        order._action_cancel()
        self.refund(order)
        order.action_draft()
        with self.refused(UserError, "is on an invoice"):
            self.kind(order, "deposit_back").unlink()
        # The whole rental may go: nothing is held.
        order.order_line.filtered("pan_is_rental").unlink()
        self.assertFalse(order.order_line)

    def test_held_line_deleted(self):
        order = self.make_order(self.chair, 3, confirm=True)
        self.pay(self.invoice(order))
        order._action_cancel()
        order.action_draft()
        for lines in (
            self.kind(order, "deposit"),
            order.order_line.filtered("pan_is_rental"),
        ):
            with self.refused(UserError, "is on an invoice"):
                lines.unlink()
        with self.refused(UserError, "deposit on an invoice"):
            order.unlink()
        order._action_cancel()
        self.assertEqual(self.refund(order).amount_total, 60)
        order.unlink()

    def test_credit_note_changed(self):
        """What is taken off by hand would stay on the account, and nobody could give it back."""
        order = self.make_paid()
        self.hand_over(order, "return")
        for vals in ({"price_unit": 15}, {"quantity": 2}, {"discount": 10}):
            move = self.refund(order, post=False)
            move.invoice_line_ids.write(vals)
            with self.refused(UserError, "use Refund Deposit"):
                move.action_post()
            move.button_cancel()
        self.assertEqual(self.refund(order).amount_total, 60)
        self.assertEqual(self.booked(order), 0)

    def test_unpaid_invoices(self):
        """Two invoices that nobody paid: the customer gets no money for them."""
        order = self.make_order(self.chair, 3, confirm=True)
        first = self.invoice(order)
        order.order_line.filtered("pan_is_rental").product_uom_qty = 5
        second = self.invoice(order)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        move = self.refund(order)
        self.assertEqual(move.amount_total, 100)
        self.assertEqual(move.amount_residual, 0)
        self.assertEqual((first | second).mapped("amount_total"), [69, 46])
        self.assertEqual(sum((first | second).mapped("amount_residual")), 15)
        self.assertEqual(order.pan_deposit_held, 0)

    def test_taken_back_and_refunded(self):
        """A credit note that was itself taken back is no refund."""
        order = self.make_paid()
        self.hand_over(order, "return")
        self.refund(order)._reverse_moves(cancel=True)
        self.assertEqual((order.pan_deposit_held, order.pan_deposit_refunded), (60, 0))
        self.refund(order)
        self.assertEqual((order.pan_deposit_held, order.pan_deposit_refunded), (0, 60))
        self.assertEqual(self.booked(order), 0)

    def test_name_in_every_language(self):
        """The one who is first does not choose the language for everybody."""
        self.env["res.lang"]._activate_lang("nl_NL")
        self.env["ir.module.module"].search(
            [("name", "=", "pan_rental")]
        )._update_translations(["nl_NL"])
        self.company.pan_deposit_product_id = False
        self.company.pan_rental_cost_product_id = False
        company = self.company.with_context(lang="nl_NL")
        for product, names in (
            (company._pan_get_deposit_product(), ("Deposit", "Borg")),
            (company._pan_get_cost_product(), ("Rental Costs", "Verhuurkosten")),
        ):
            self.assertEqual(
                tuple(
                    product.with_context(lang=lang).name for lang in ("en_US", "nl_NL")
                ),
                names,
            )
