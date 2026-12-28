# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields
from odoo.addons.pan_rental.tests.deposit_common import DepositCase
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged

REFUSED = "Take the payment from the sales order."


@tagged("post_install", "-at_install")
class TestPos(DepositCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        journal = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.company.id)], limit=1
        )
        cls.method = cls.env["pos.payment.method"].create(
            {"name": "Card", "journal_id": journal.id, "company_id": cls.company.id}
        )
        cls.till = cls.env["pos.config"].create(
            {
                "name": "Counter",
                "company_id": cls.company.id,
                "payment_method_ids": [Command.set(cls.method.ids)],
            }
        )
        cls.till.open_ui()
        cls.session = cls.till.current_session_id
        cls.cashier = new_test_user(
            cls.env,
            "cashier",
            groups="sales_team.group_sale_salesman_all_leads,point_of_sale.group_pos_user",
            company_id=cls.company.id,
            company_ids=[Command.set(cls.company.ids)],
        )

    def make_sale(self):
        return self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [Command.create({"product_id": self.napkin.id})],
            }
        )

    def ring(self, line=None, state="paid", **vals):
        """What the till sends, for one line of a sales order."""
        amount = vals.get("price_unit", line.price_total if line else 10)
        order = {
            "uuid": f"pan-{line.id if line else 0}-{len(self.session.order_ids)}",
            "state": state,
            "session_id": self.session.id,
            "company_id": self.company.id,
            "user_id": self.cashier.id,
            "partner_id": self.partner.id,
            "pricelist_id": False,
            "fiscal_position_id": False,
            "date_order": fields.Datetime.to_string(fields.Datetime.now()),
            "to_invoice": False,
            "amount_tax": 0,
            "amount_return": 0,
            "amount_total": amount,
            "amount_paid": amount if state == "paid" else 0,
            "lines": [
                Command.create(
                    {
                        "product_id": line.product_id.id if line else self.napkin.id,
                        "qty": 1,
                        "price_unit": amount,
                        "price_subtotal": amount,
                        "price_subtotal_incl": amount,
                        "discount": 0,
                        "tax_ids": [],
                        "pack_lot_ids": [],
                        "sale_order_origin_id": line.order_id.id if line else False,
                        "sale_order_line_id": line.id if line else False,
                        **vals,
                    }
                )
            ],
            "payment_ids": [
                Command.create(
                    {
                        "amount": amount,
                        "name": fields.Datetime.to_string(fields.Datetime.now()),
                        "payment_method_id": self.method.id,
                    }
                )
            ]
            if state == "paid"
            else [],
        }
        data = self.env["pos.order"].with_user(self.cashier).sync_from_ui([order])
        return self.env["pos.order"].browse(data["pos.order"][0]["id"])

    def pay_till(self, order):
        order.add_payment(
            {
                "pos_order_id": order.id,
                "amount": order.amount_total,
                "payment_method_id": self.method.id,
            }
        )

    def test_not_opened(self):
        """A quotation and a confirmed rental are refused before anything is on the screen of the till."""
        orders = self.make_order(self.chair, 3), self.make_paid(3, pay=False)
        for order in orders:
            with self.refused(UserError, f"{order.name} is a rental. {REFUSED}"):
                order.with_user(self.cashier).load_sale_order_from_pos(self.till.id)

    def test_not_settled(self):
        """Not the rental, not its deposit, and not a down payment, whatever a till sends."""
        for confirm in (False, True):
            order = self.make_order(self.chair, 3, confirm=confirm)
            state = order.state
            down = {"sale_order_line_id": False, "price_unit": 20}
            for line in order.order_line:
                for vals in ({}, down, {"sale_order_origin_id": False}):
                    with self.refused(UserError, REFUSED):
                        self.ring(line, **vals)
            self.assertEqual(order.state, state)
            self.assertFalse(order.pos_order_line_ids)
        self.assertFalse(self.session.order_ids)

    def test_became_a_rental(self):
        """The till had it open when a colleague made it a rental."""
        sale = self.make_sale()
        waiting = self.ring(sale.order_line, state="draft")
        self.assertEqual(waiting.state, "draft")
        sale.write(
            {
                "pan_is_rental": True,
                "pan_rental_start": self.start,
                "pan_rental_stop": self.start.replace(day=17),
            }
        )
        self.pay_till(waiting)
        with self.refused(UserError, REFUSED):
            waiting.action_pos_order_paid()

    def test_sale_as_before(self):
        """What is sold is settled at the till, also by the side of a rental."""
        sale = self.make_sale()
        data = sale.with_user(self.cashier).load_sale_order_from_pos(self.till.id)
        self.assertEqual(data["sale.order"][0]["id"], sale.id)
        self.assertEqual(self.ring(sale.order_line).state, "paid")
        self.assertEqual(sale.state, "sale")
        self.assertEqual(sale.amount_unpaid, 0)
        self.assertEqual(self.ring().state, "paid")

    def test_old_ones_go_back(self):
        """A rental that the till took before this module was there is refunded at the till, and the session closes."""
        order = self.make_order(self.chair, 3)
        taken = self.ring()
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE pos_order_line SET sale_order_origin_id = %s WHERE order_id = %s",
            [order.id, taken.id],
        )
        self.env.invalidate_all()
        self.assertEqual(taken.lines.sale_order_origin_id, order)
        back = taken._refund()
        self.assertEqual(back.lines.sale_order_origin_id, order)
        self.pay_till(back)
        back.action_pos_order_paid()
        self.assertEqual(back.state, "paid")
        self.session.action_pos_session_closing_control()
        self.assertEqual(self.session.state, "closed")
