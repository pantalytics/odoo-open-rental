# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_rental.tests import test_concurrent
from odoo.exceptions import UserError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestRoomConcurrent(test_concurrent.TestConcurrent):
    """The same two people, for the last room."""

    # Those of the drill are run by pan_rental.
    test_the_last_piece = test_the_same_pickup = test_the_same_refund = None

    def setUp(self):
        super().setUp()
        orders, product_id, __ = self.ids
        with self.transaction() as cr:
            env = self.env(cr)
            product = env["product.product"].browse(product_id)
            role = env["pan.planning.role"].create({"name": product.name})
            room = env["resource.resource"].create(
                {
                    "name": product.name,
                    "resource_type": "material",
                    "calendar_id": False,
                    "pan_role_ids": [(6, 0, role.ids)],
                }
            )
            values = {
                "type": "service",
                "pan_is_planned": True,
                "pan_planning_role_id": role.id,
            }
            product.write(values)
            # A second product for the same room, so that the product is not what they meet on.
            other = product.copy({"name": product.name})
            env["sale.order"].browse(orders[1]).order_line.product_id = other
            self.room = room.id, role.id, other.id

    def clean(self):
        room, role, other = self.room
        with self.transaction() as cr:
            env = self.env(cr)
            env["pan.planning.shift"].search([("role_id", "=", role)]).unlink()
            cr.execute("DELETE FROM sale_order WHERE id = ANY(%s)", [self.ids[0]])
            cr.execute("DELETE FROM pan_rental_guard WHERE id = %s", [other])
            env.invalidate_all()
            env["product.product"].browse(other).product_tmpl_id.unlink()
            env["resource.resource"].browse(room).unlink()
        super().clean()
        with self.transaction() as cr:
            self.env(cr)["pan.planning.role"].browse(role).unlink()

    def names(self, results):
        return sorted(type(result).__name__ for result in results)

    def test_the_last_room(self):
        results = self.both(
            *(
                lambda env, order=order: (
                    env["sale.order"].browse(order).action_confirm()
                )
                for order in self.ids[0]
            )
        )
        self.assertEqual(self.names(results), ["UserError", "bool"])
        with self.transaction() as cr:
            env = self.env(cr)
            shifts = env["pan.planning.shift"].search([("role_id", "=", self.room[1])])
            self.assertEqual(shifts.resource_id.ids, [self.room[0]])
            self.assertEqual(len(shifts), 1)

    def test_paying_for_the_last_room(self):
        results = self.both(
            *(
                lambda env, order=order: (
                    env["sale.order"].browse(order)._pan_hold() or True
                )
                for order in self.ids[0]
            )
        )
        self.assertEqual(self.names(results), ["UserError", "bool"])
        self.assertIsInstance(
            next(result for result in results if result is not True), UserError
        )

    def test_both_waited_for_the_room(self):
        """A serial number that goes to another shop plans the rest of its order again, for more orders at a time."""
        with self.transaction() as cr:
            env = self.env(cr)
            room = env["resource.resource"].browse(self.room[0])
            spare = room.copy({"pan_role_ids": [(6, 0, room.pan_role_ids.ids)]})
            orders = env["sale.order"].browse(self.ids[0])
            orders.action_confirm()
            self.assertEqual(len(orders.order_line.pan_shift_ids), 2)
            orders.order_line.pan_shift_ids.resource_id = False
            self.env(cr).flush_all()
            spare.unlink()
        results = self.both(
            *(
                lambda env, order=order: (
                    env["sale.order"].browse(order)._pan_choose_pieces() or True
                )
                for order in self.ids[0]
            )
        )
        self.assertEqual(results, [True, True])
        with self.transaction() as cr:
            shifts = self.env(cr)["pan.planning.shift"].search(
                [("role_id", "=", self.room[1])]
            )
            self.assertEqual(len(shifts), 2)
            self.assertEqual(len(shifts.filtered("resource_id")), 1)
