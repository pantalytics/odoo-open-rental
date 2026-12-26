# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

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

    def test_dialog_shows_no_order_of_a_colleague(self):
        order = self.make_order(confirm=True, user_id=self.env.user.id)
        self.env.flush_all()
        self.env.invalidate_all()
        user = self.salesman("own")
        dialog = self.env["pan.rental.handover.wizard"].with_user(user)
        vals = {"order_id": order.id, "kind": "pickup"}
        with self.assertRaises(AccessError):
            dialog.create(vals)
        # As the browser opens it, before anything is saved.
        with self.assertRaises(AccessError):
            dialog.onchange(vals, [], {"partner_id": {}, "line_ids": {"fields": {}}})
        own = self.make_order(self.chair, confirm=True, user_id=user.id)
        mine = dialog.create({"order_id": own.id, "kind": "pickup"})
        with self.assertRaises(AccessError):
            mine.order_id = order
        with self.assertRaises(AccessError):
            self.assertTrue(mine.line_ids)
            mine.line_ids.order_line_id = order.order_line

    def test_dialog_shows_no_order_of_another_company(self):
        order = self.make_order(confirm=True)
        other = self.env["res.company"].create({"name": "Other"})
        user = new_test_user(
            self.env,
            "elsewhere",
            groups="base.group_user,sales_team.group_sale_manager",
            company_id=other.id,
            company_ids=[(6, 0, other.ids)],
        )
        self.env.flush_all()
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            self.env["pan.rental.handover.wizard"].with_user(user).with_context(
                allowed_company_ids=other.ids
            ).create({"order_id": order.id, "kind": "pickup"})

    def test_dialog_is_of_who_opened_it(self):
        """Two who may both see the order; the dialog itself is still nobody else's."""
        first, second = (
            self.salesman(login, "sales_team.group_sale_manager")
            for login in ("one", "two")
        )
        order = self.make_order(confirm=True)
        dialog = (
            self.env["pan.rental.handover.wizard"]
            .with_user(first)
            .create({"order_id": order.id, "kind": "pickup"})
        )
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertTrue(dialog.line_ids)
        for record in (dialog, dialog.line_ids):
            with self.assertRaises(AccessError):
                record.with_user(second).read(["display_name"])

    def test_nobody_writes_what_is_away(self):
        order = self.make_order(quantity=2, confirm=True)
        self.hand_over(order, "pickup", 1)
        line = order.order_line.with_user(
            self.salesman("clerk", "sales_team.group_sale_salesman_all_leads")
        )
        for name in ("qty_delivered", "pan_qty_out", "pan_qty_returned"):
            with self.assertRaises(UserError):
                line.write({name: 2})
            with self.assertRaises(UserError):
                self.env["sale.order.line"].with_user(line.env.user).create(
                    {"order_id": order.id, "product_id": self.chair.id, name: 1}
                )
        # A screen that sends back what is there.
        line.write({"qty_delivered": 1})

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
