# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import threading
import uuid
from datetime import datetime, timedelta

from odoo import SUPERUSER_ID, api
from odoo.exceptions import UserError
from odoo.modules.registry import DummyRLock, Registry
from odoo.service.model import retrying
from odoo.sql_db import db_connect
from odoo.tests import BaseCase, get_db_name, tagged
from odoo.tools import mute_logger


class ConcurrentCase(BaseCase):
    """Two people at the same moment, each in a transaction of its own that is committed: a test in one transaction
    proves nothing about that. What is made here is removed at the end."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dbname = get_db_name()
        cls.registry = Registry(cls.dbname)
        # The tests run while the registry is locked by the thread that loads it; ours are other threads.
        lock = Registry._lock
        Registry._lock = DummyRLock()
        cls.addClassCleanup(setattr, Registry, "_lock", lock)

    def transaction(self):
        return db_connect(self.dbname).cursor()

    def env(self, cr):
        return api.Environment(cr, SUPERUSER_ID, {})

    def setUp(self):
        super().setUp()
        self.addCleanup(self.clean)
        name = f"concurrent {uuid.uuid4()}"
        with self.transaction() as cr:
            env = self.env(cr)
            product = env["product.product"].create(
                {
                    "name": name,
                    "pan_rent_ok": True,
                    "pan_preparation_hours": 0,
                    "pan_rental_price_ids": [
                        (
                            0,
                            0,
                            {
                                "period_id": env.ref("pan_rental.period_day").id,
                                "price": 1,
                            },
                        )
                    ],
                }
            )
            product.pan_rental_pieces = 1
            partner = env["res.partner"].create({"name": name})
            start = datetime(2031, 1, 14, 9)
            orders = env["sale.order"].create(
                [
                    {
                        "partner_id": partner.id,
                        "pan_is_rental": True,
                        "pan_rental_start": start,
                        "pan_rental_stop": start + timedelta(days=1),
                        "order_line": [(0, 0, {"product_id": product.id})],
                    }
                    for __ in range(2)
                ]
            )
            self.ids = orders.ids, product.id, partner.id

    def clean(self):
        orders, product, partner = self.ids
        with self.transaction() as cr:
            env = self.env(cr)
            template = env["product.product"].browse(product).product_tmpl_id.id
            cr.execute("DELETE FROM sale_order WHERE id = ANY(%s)", [orders])
            cr.execute(
                "DELETE FROM mail_message WHERE model = 'sale.order' AND res_id = ANY(%s)",
                [orders],
            )
            cr.execute("DELETE FROM pan_rental_guard WHERE id = %s", [product])
            env["product.template"].browse(template).unlink()
            env["res.partner"].browse(partner).unlink()

    def both(self, *work):
        """Runs both with a snapshot that was taken before either wrote, as two requests of Odoo do."""
        ready = threading.Barrier(2, timeout=30)
        results = [None, None]

        def run(index, function):
            waited = []
            with self.transaction() as cr:
                env = self.env(cr)

                def once():
                    cr.execute("SELECT 1")
                    if not waited:
                        waited.append(True)
                        ready.wait()
                    return function(env)

                try:
                    results[index] = retrying(once, env) or True
                except UserError as error:
                    cr.rollback()
                    results[index] = error

        threads = [
            threading.Thread(target=run, args=(index, function))
            for index, function in enumerate(work)
        ]
        with mute_logger("odoo.sql_db", "odoo.service.model"):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(90)
        return results


@tagged("post_install", "-at_install")
class TestConcurrent(ConcurrentCase):
    def test_the_last_piece(self):
        orders = self.ids[0]
        results = self.both(
            *(
                lambda env, order=order: (
                    env["sale.order"].browse(order).action_confirm()
                )
                for order in orders
            )
        )
        self.assertEqual(
            sorted(type(result).__name__ for result in results), ["UserError", "bool"]
        )
        with self.transaction() as cr:
            states = self.env(cr)["sale.order"].browse(orders).mapped("state")
        self.assertEqual(sorted(states), ["draft", "sale"])

    def test_the_same_pickup(self):
        order_id = self.ids[0][0]
        with self.transaction() as cr:
            self.env(cr)["sale.order"].browse(order_id).action_confirm()

        def pick_up(env):
            order = env["sale.order"].browse(order_id)
            order._pan_hand_over("pickup", [(order.order_line, 1, {})])
            return True

        results = self.both(pick_up, pick_up)
        self.assertEqual(
            sorted(type(result).__name__ for result in results), ["UserError", "bool"]
        )
        with self.transaction() as cr:
            line = self.env(cr)["sale.order"].browse(order_id).order_line
            self.assertEqual(line.qty_delivered, 1)

    def test_the_same_refund(self):
        """Refund Deposit pressed twice: one credit note."""
        order_id, product_id = self.ids[0][0], self.ids[1]
        with self.transaction() as cr:
            env = self.env(cr)
            company = env.company
            before = company.pan_deposit_account_id.id, company.pan_deposit_product_id
            account = env["account.account"].create(
                {
                    "name": "Concurrent deposits",
                    "code": "219987",
                    "account_type": "liability_current",
                }
            )
            made = [account.id]
            self.addCleanup(self.clean_deposit, before[0], bool(before[1]), made)
            company.pan_deposit_account_id = account
            env["product.product"].browse(product_id).pan_deposit = 20
            order = env["sale.order"].browse(order_id)
            order.order_line._pan_make_deposit()
            order.action_confirm()
            order._create_invoices().action_post()
            order._pan_hand_over("pickup", [(order._pan_get_rental_lines(), 1, {})])
            order._pan_hand_over("return", [(order._pan_get_rental_lines(), 1, {})])
            self.assertTrue(order.pan_has_refund)

        def refund(env):
            env["sale.order"].browse(order_id)._pan_refund_deposit()
            return True

        results = self.both(refund, refund)
        self.assertEqual(
            sorted(type(result).__name__ for result in results), ["UserError", "bool"]
        )
        with self.transaction() as cr:
            moves = self.env(cr)["sale.order"].browse(order_id).invoice_ids
            self.assertEqual(
                sorted(moves.mapped("move_type")), ["out_invoice", "out_refund"]
            )

    def clean_deposit(self, account, had_product, made):
        with self.transaction() as cr:
            env = self.env(cr)
            company = env.company
            moves = env["sale.order"].browse(self.ids[0]).invoice_ids.ids
            for table, column in (
                ("mail_message", "model = 'account.move' AND res_id"),
                ("account_move", "id"),
            ):
                cr.execute(f"DELETE FROM {table} WHERE {column} = ANY(%s)", [moves])
            cr.execute("DELETE FROM sale_order WHERE id = ANY(%s)", [self.ids[0]])
            env.invalidate_all()
            product = company.pan_deposit_product_id
            company.pan_deposit_account_id = account
            if not had_product:
                company.pan_deposit_product_id = False
                product.product_tmpl_id.unlink()
            env["account.account"].browse(made).unlink()
