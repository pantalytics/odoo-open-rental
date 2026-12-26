# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import RentalCase


@tagged("post_install", "-at_install")
class TestRights(RentalCase):
    def test_own_orders_only(self):
        order = self.make_order(confirm=True, user_id=self.env.user.id)
        self.hand_over(order, "pickup")
        user = self.salesman("own")
        handover = order.order_line.pan_handover_ids.with_user(user)
        self.assertFalse(handover.search([("order_id", "=", order.id)]))
        with self.assertRaises(AccessError):
            handover.action_undo()
        with self.assertRaises(AccessError):
            order.with_user(user)._pan_hand_over(
                "return", [(order.order_line.with_user(user), 1, {})]
            )
        self.assertFalse(
            self.env["pan.rental.report"]
            .with_user(user)
            .search([("order_id", "=", order.id)])
        )

    def test_prices_are_for_managers(self):
        user = self.salesman("sells")
        price = self.drill.product_tmpl_id.pan_rental_price_ids[0]
        self.assertTrue(price.with_user(user).price)
        with self.assertRaises(AccessError):
            price.with_user(user).price = 1
        with self.assertRaises(AccessError):
            self.day.with_user(user).duration = 2
        boss = self.salesman("boss", "sales_team.group_sale_manager")
        price.with_user(boss).price = 1

    def test_guard_is_for_nobody(self):
        boss = self.salesman("boss", "sales_team.group_sale_manager")
        with self.assertRaises(AccessError):
            self.env["pan.rental.guard"].with_user(boss).search([])
