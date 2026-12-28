# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo.addons.pan_rental.tests.test_concurrent import ConcurrentCase
from odoo.exceptions import UserError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestConcurrentStock(ConcurrentCase):
    """One piece with a serial number, and what two shops do to each other. Order one is from the first shop, order
    two from the second."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.clean_stock)
        with self.transaction() as cr:
            env = self.env(cr)
            company = env.company
            product = env["product.product"].browse(self.ids[1])
            product.write({"is_storable": True, "tracking": "serial"})
            here = env["stock.warehouse"].search(
                [("company_id", "=", company.id)], limit=1
            )
            vals = {"name": "Second shop", "code": "2ND", "company_id": company.id}
            # Odoo archives a warehouse, it does not delete one: the next test takes it again.
            there = (
                env["stock.warehouse"]
                .with_context(active_test=False)
                .search([("code", "=", "2ND"), ("company_id", "=", company.id)])
            )
            if there:
                there.active = True
            else:
                there = there.create(vals)
            lot = env["stock.lot"].create({"name": "ONE", "product_id": product.id})
            env["stock.quant"]._update_available_quantity(
                product, here.lot_stock_id, 1, lot_id=lot
            )
            self.lot, self.here, self.there = lot.id, here.id, there.id

    def clean_stock(self):
        """Before the rest: the last cleanup that is added runs first."""
        with self.transaction() as cr:
            env = self.env(cr)
            product = self.ids[1]
            cr.execute("DELETE FROM sale_order WHERE id = ANY(%s)", [self.ids[0]])
            for table in ("stock_move_line", "stock_move", "stock_quant", "stock_lot"):
                cr.execute(f"DELETE FROM {table} WHERE product_id = %s", [product])
            env.invalidate_all()
            env["stock.warehouse"].browse(self.there).active = False

    def move(self, env):
        """The one piece goes to the second shop with an internal transfer."""
        here = env["stock.warehouse"].browse(self.here).lot_stock_id
        there = env["stock.warehouse"].browse(self.there).lot_stock_id
        product = env["product.product"].browse(self.ids[1])
        move = env["stock.move"].create(
            {
                "product_id": product.id,
                "product_uom_qty": 1,
                "location_id": here.id,
                "location_dest_id": there.id,
                "picked": True,
                "move_line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "quantity": 1,
                            "lot_id": self.lot,
                            "location_id": here.id,
                            "location_dest_id": there.id,
                        },
                    )
                ],
            }
        )
        move._action_done()
        return True

    def check_once(self):
        """The second shop promises the piece; the first does not have it any more."""
        first, second = self.ids[0][:2]
        with self.transaction() as cr:
            env = self.env(cr)
            order = env["sale.order"].browse(second)
            order.warehouse_id = self.there
            order.action_confirm()
        with self.transaction() as cr:
            first, second = self.env(cr)["sale.order"].browse((first, second))
            self.assertEqual(second.order_line.pan_lot_ids.ids, [self.lot])
            self.assertFalse(first.order_line.pan_lot_ids)
            if first.state == "sale":
                self.assertTrue(first.pan_is_short)

    def test_a_transfer_while_it_is_promised(self):
        first = self.ids[0][0]
        results = self.both(
            self.move, lambda env: env["sale.order"].browse(first).action_confirm()
        )
        self.assertIs(results[0], True)
        self.check_once()

    def test_back_at_another_shop_while_it_is_promised(self):
        """A third order has it now; the first counts on it for the week after."""
        first = self.ids[0][0]
        with self.transaction() as cr:
            env = self.env(cr)
            third = env["sale.order"].browse(first).copy()
            self.ids[0].append(third.id)
            third.action_confirm()
            third._pan_hand_over(
                "pickup", [(third.order_line, 1, {"lot_id": self.lot})]
            )
            order = env["sale.order"].browse(first)
            order.write(
                {
                    "pan_rental_start": order.pan_rental_start + timedelta(days=7),
                    "pan_rental_stop": order.pan_rental_stop + timedelta(days=7),
                }
            )

        def bring_back(env):
            order = env["sale.order"].browse(third.id)
            extra = {"lot_id": self.lot, "warehouse_id": self.there}
            order._pan_hand_over("return", [(order.order_line, 1, extra)])
            return True

        results = self.both(
            bring_back, lambda env: env["sale.order"].browse(first).action_confirm()
        )
        self.assertIs(results[0], True)
        self.assertIsInstance(results[1], (bool, UserError))
        self.check_once()

    def test_the_same_pickup(self):
        order_id = self.ids[0][0]
        with self.transaction() as cr:
            self.env(cr)["sale.order"].browse(order_id).action_confirm()

        def pick_up(env):
            order = env["sale.order"].browse(order_id)
            order._pan_hand_over(
                "pickup", [(order.order_line, 1, {"lot_id": self.lot})]
            )
            return True

        results = self.both(pick_up, pick_up)
        self.assertEqual(
            sorted(type(result).__name__ for result in results), ["UserError", "bool"]
        )
