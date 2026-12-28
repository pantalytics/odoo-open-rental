# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_rental.tests.common import RentalCase
from odoo.fields import Command
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestLoyalty(RentalCase):
    def test_no_discount_on_a_deposit(self):
        """Ten percent off is of the rental, and the deposit does not help to reach a minimum."""
        self.company.pan_deposit_account_id = self.env["account.account"].create(
            {
                "name": "Deposits of customers",
                "code": "299999",
                "account_type": "liability_current",
                "company_ids": [Command.set(self.company.ids)],
            }
        )
        self.chair.pan_deposit = 20
        program = self.env["loyalty.program"].create(
            {
                "name": "Ten percent",
                "program_type": "promotion",
                "trigger": "auto",
                "applies_on": "current",
                "company_id": self.company.id,
                "rule_ids": [Command.create({"minimum_amount": 10})],
                "reward_ids": [
                    Command.create(
                        {
                            "reward_type": "discount",
                            "discount": 10,
                            "discount_mode": "percent",
                            "discount_applicability": "order",
                        }
                    )
                ],
            }
        )
        order = self.make_order(self.chair, 3)
        order._update_programs_and_rewards()
        self.assertFalse(order._get_claimable_rewards())
        order.order_line[0].product_uom_qty = 10
        order._update_programs_and_rewards()
        [(coupon, reward)] = order._get_claimable_rewards().items()
        order._apply_program_reward(reward, coupon)
        self.assertEqual(reward.program_id, program)
        self.assertEqual(order.amount_total, 30 - 3 + 200)
