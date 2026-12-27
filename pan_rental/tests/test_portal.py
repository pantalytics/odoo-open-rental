# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.fields import Command
from odoo.tests import HttpCase, tagged

from .common import RentalCase


@tagged("post_install", "-at_install")
class TestPortal(RentalCase, HttpCase):
    """W24: a customer chooses how many on their quotation, and reads how many there are."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tent = cls.make_product("Tent", {cls.day: 60}, pieces=1)
        cls.order = cls.make_order(cls.chair, 40)
        cls.order.order_line = [
            Command.create(
                {
                    "name": "Options",
                    "display_type": "line_section",
                    "is_optional": True,
                    "sequence": 50,
                }
            ),
            Command.create(
                {"product_id": cls.tent.id, "product_uom_qty": 0, "sequence": 51}
            ),
            Command.create(
                {"product_id": cls.chair.id, "product_uom_qty": 0, "sequence": 52}
            ),
        ]
        cls.order.action_quotation_sent()
        cls.options = cls.order.order_line.filtered(
            lambda line: line.product_id and line._can_be_edited_on_portal()
        )

    def choose(self, line, **params):
        answer = self.url_open(
            f"/my/orders/{self.order.id}/update_line_dict",
            json={
                "jsonrpc": "2.0",
                "method": "call",
                "params": {
                    "line_id": line.id,
                    "access_token": self.order._portal_ensure_token(),
                    **params,
                },
            },
        ).json()
        self.assertNotIn("error", answer)
        self.env.invalidate_all()
        result = answer.get("result")
        # A stranger is sent to the start of the portal.
        return result.get("pan_problem") if isinstance(result, dict) else None

    def test_more_than_there_are(self):
        self.assertEqual(self.options.product_id, self.tent | self.chair)
        tent, chair = self.options
        self.assertFalse(self.choose(tent))
        self.assertEqual(tent.product_uom_qty, 1)
        amount = self.order.amount_total
        # One more, or typed.
        for params in ({}, {"input_quantity": 2}):
            self.assertEqual(
                self.choose(tent, **params), "Only 1 available in this period."
            )
            self.assertEqual(tent.product_uom_qty, 1)
            self.assertEqual(self.order.amount_total, amount)
        # 200 chairs, 40 of them are on another line of this quotation.
        self.assertIn("Only 160 ", self.choose(chair, input_quantity=161))
        self.assertEqual(chair.product_uom_qty, 0)
        self.assertFalse(self.choose(chair, input_quantity=160))
        self.assertEqual(chair.product_uom_qty, 160)

    def test_gone(self):
        """Somebody else has them: fewer is still possible, more is not."""
        chair = self.options[1]
        self.assertFalse(self.choose(chair, input_quantity=60))
        self.make_order(self.chair, 150, confirm=True)
        self.assertIn("Only 10 ", self.choose(chair, input_quantity=61))
        self.assertFalse(self.choose(chair, input_quantity=30))
        self.assertEqual(chair.product_uom_qty, 30)
        self.make_order(self.tent, 1, confirm=True)
        self.assertEqual(self.choose(self.options[0]), "Not available in this period.")

    def test_not_theirs(self):
        """Without the token, a line of somebody else, or one that is no option: nothing happens, nothing is said."""
        tent = self.options[0]
        self.assertIsNone(self.choose(tent, access_token="x", input_quantity=9))
        self.assertEqual(tent.product_uom_qty, 0)
        other = self.make_order(self.tent, 1).order_line
        self.assertIsNone(self.choose(other, input_quantity=9))
        self.assertEqual(other.product_uom_qty, 1)
        fixed = self.order.order_line[0]
        self.assertIsNone(self.choose(fixed, input_quantity=9999))
        self.assertEqual(fixed.product_uom_qty, 40)

    def test_what_is_sold(self):
        self.order.order_line = [
            Command.create(
                {"product_id": self.napkin.id, "product_uom_qty": 0, "sequence": 53}
            )
        ]
        napkin = self.order.order_line.filtered(
            lambda line: line.product_id == self.napkin
        )
        self.assertFalse(self.choose(napkin, input_quantity=5000))
        self.assertEqual(napkin.product_uom_qty, 5000)
