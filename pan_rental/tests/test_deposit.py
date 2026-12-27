# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""Money that is held: what a customer pays with the rental and gets back."""

from odoo.exceptions import (
    RedirectWarning,
    UserError,
    ValidationError,
)
from odoo.fields import Command
from odoo.tests import tagged

from .common import DAY
from .deposit_common import DepositCase


@tagged("post_install", "-at_install")
class TestDeposit(DepositCase):
    def test_line_of_its_own(self):
        order = self.make_order(self.chair, 3)
        deposit = self.deposit(order)
        self.assertEqual(
            (deposit.product_uom_qty, deposit.price_unit, deposit.name),
            (3, 20, "Deposit\nChair"),
        )
        self.assertFalse(deposit.tax_ids)
        self.assertEqual(order.amount_total, 9 + 60)
        order.order_line[0].product_uom_qty = 5
        self.assertEqual(deposit.product_uom_qty, 5)
        order.pan_rental_stop += 4 * DAY
        self.assertEqual((deposit.price_unit, deposit.product_uom_qty), (20, 5))
        order.order_line[0].unlink()
        self.assertFalse(order.order_line)
        self.assertEqual(order.amount_total, 0)

    def test_no_deposit(self):
        self.assertFalse(self.deposit(self.make_order(self.drill)))

    def test_another_product(self):
        order = self.make_order(self.drill)
        line = order.order_line
        line.product_id = self.chair
        self.assertEqual(self.deposit(order).price_unit, 20)
        line.product_id = self.drill
        self.assertFalse(self.deposit(order))

    def test_taken_off_stays_off(self):
        """Somebody the owner knows pays none."""
        order = self.make_order(self.chair, 3)
        self.deposit(order).unlink()
        order.order_line.product_uom_qty = 4
        order.action_confirm()
        self.assertFalse(self.deposit(order))
        self.assertEqual(self.invoice(order).amount_total, 12)

    def test_update_prices(self):
        order = self.make_order(self.chair, 3)
        self.chair.pan_deposit = 25
        self.assertEqual(self.deposit(order).price_unit, 20)
        order.action_update_prices()
        self.assertEqual(self.deposit(order).price_unit, 25)

    def test_sold_has_none(self):
        self.chair.sale_ok = True
        order = self.make_order(self.chair, 3)
        order.order_line[0].pan_is_rental = False
        self.assertFalse(self.deposit(order))

    def test_copy(self):
        copy = self.make_order(self.chair, 3).copy()
        self.assertEqual(self.deposit(copy).mapped("product_uom_qty"), [3])
        self.assertEqual(self.deposit(copy).pan_cost_of_id.order_id, copy)

    def test_dozens(self):
        dozen = self.env.ref("uom.product_uom_dozen")
        order = self.make_order(self.chair, 1)
        order.order_line[0].product_uom_id = dozen
        self.assertEqual(self.deposit(order).product_uom_qty, 12)

    def test_no_discount(self):
        """Not of a pricelist, not of the dialog, not of everything together."""
        self.env.user.group_ids += self.env.ref("sale.group_discount_per_so_line")
        pricelist = self.env["product.pricelist"].create(
            {
                "name": "Half",
                "currency_id": self.company.currency_id.id,
                "company_id": self.company.id,
                "item_ids": [
                    Command.create({"compute_price": "percentage", "percent_price": 50})
                ],
            }
        )
        order = self.make_order(self.chair, 3, pricelist_id=pricelist.id)
        deposit = self.deposit(order)
        self.assertEqual((deposit.price_unit, deposit.discount), (20, 0))
        wizard = {"sale_order_id": order.id, "discount_percentage": 0.1}
        dialog = self.env["sale.order.discount"]
        dialog.create(
            {**wizard, "discount_type": "sol_discount"}
        ).action_apply_discount()
        self.assertEqual(order.order_line[0].discount, 10)
        self.assertEqual(deposit.discount, 0)
        order.order_line[0].discount = 0
        before = order.amount_total
        dialog.create(
            {**wizard, "discount_type": "so_discount"}
        ).action_apply_discount()
        rent = order.order_line[0].price_total
        self.assertAlmostEqual(before - order.amount_total, rent / 10)

    # ----------------------------------------------------------------------------------------------- account

    def test_booked_as_a_liability(self):
        order = self.make_order(self.chair, 3, confirm=True)
        move = self.invoice(order)
        line = move.invoice_line_ids.filtered(
            lambda line: line.product_id == self.company.pan_deposit_product_id
        )
        self.assertEqual(line.account_id, self.account)
        self.assertEqual((line.price_total, line.tax_ids.ids), (60, []))
        income = move.line_ids.filtered(lambda line: line.account_type == "income")
        self.assertEqual(-sum(income.mapped("balance")), 9)

    def test_no_account(self):
        """Named, and never on another account. The product keeps what was typed: the first order asks for it."""
        self.company.pan_deposit_account_id = False
        self.drill.pan_deposit = 10
        self.assertEqual(self.drill.pan_deposit, 10)
        order = self.make_order(self.chair, 3)
        with self.refused(RedirectWarning, "Hire has no Deposit Account") as caught:
            order.action_confirm()
        action = self.env.ref("pan_rental.settings_action")
        self.assertEqual(caught.exception.args[1:3], (action.id, "Settings"))
        # Who may not open the settings gets no button to them.
        salesman = self.salesman("counter", "sales_team.group_sale_salesman_all_leads")
        with self.refused(UserError, "Hire has no Deposit Account"):
            order.with_user(salesman).action_confirm()
        self.assertEqual(order.state, "draft")
        # A customer who signed is not bothered with it.
        order.with_context(sale_include_signature=True)._validate_order()
        self.assertEqual(order.state, "draft")
        self.assertIn("Hire has no Deposit Account", order.activity_ids.note)
        self.assertEqual(order.activity_ids.summary, "Signed, but not confirmed")
        self.company.pan_deposit_account_id = self.account
        order.action_confirm()
        self.company.pan_deposit_account_id = False
        with self.refused(UserError, "Hire has no Deposit Account"):
            order._create_invoices()

    def test_wrong_account(self):
        income = self.make_account(self.env["res.company"].create({"name": "B"}))
        with self.refused(ValidationError, "of another company"):
            self.company.pan_deposit_account_id = income
        self.account.copy({"code": "499999"}).account_type = "income"
        account = self.env["account.account"].search(
            [("code", "=", "499999"), ("account_type", "=", "income")]
        )
        with self.refused(ValidationError, "not a liability account"):
            self.company.pan_deposit_account_id = account

    def test_not_a_sale(self):
        """Not in the analysis of sales, invoices or rentals."""
        order = self.make_paid()
        self.env.flush_all()
        for model, field, domain in (
            (
                "sale.report",
                "price_subtotal",
                [("order_reference", "=", f"sale.order,{order.id}")],
            ),
            (
                "account.invoice.report",
                "price_subtotal",
                [("move_id", "in", order.invoice_ids.ids)],
            ),
            ("pan.rental.report", "price_subtotal", [("order_id", "=", order.id)]),
        ):
            if field not in self.env[model]._fields:
                field = "price"
            [(total,)] = self.env[model]._read_group(domain, [], [f"{field}:sum"])
            self.assertAlmostEqual(total, 9, msg=model)
