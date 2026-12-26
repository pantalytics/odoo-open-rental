# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields
from odoo.addons.pan_rental.tests.common import DAY
from odoo.addons.pan_rental_stock.tests.common import RentalStockCase
from odoo.exceptions import UserError
from odoo.tests import Form, tagged


@tagged("post_install", "-at_install")
class TestRepair(RentalStockCase):
    def repair(self, lot, start=True):
        repair = self.env["repair.order"].create(
            {
                "product_id": lot.product_id.id,
                "lot_id": lot.id,
                "product_qty": 1,
                "company_id": self.company.id,
            }
        )
        repair.action_validate()
        if start:
            repair.action_repair_start()
        return repair

    def pickup(self, order):
        action = order.action_pan_pickup()
        return Form(self.env[action["res_model"]].with_context(**action["context"]))

    def suggested(self, order):
        line = order.order_line[0]
        lots = self.env["stock.lot"].with_context(pan_pickup_line_id=line.id)
        found = lots.name_search("", [("pan_pickup_line_id", "=", line.id)])
        return [name for __, name in found]

    def test_not_suggested(self):
        now = fields.Datetime.now()
        order = self.make_order(self.saw, start=now, days=1, confirm=True)
        order.order_line.pan_lot_ids = self.a
        repair = self.repair(self.a, start=False)
        self.assertEqual(self.suggested(order), ["SAW-B"])
        repair.action_repair_start()
        self.assertEqual(self.suggested(order), ["SAW-B"])
        self.assertEqual(self.pickup(order).save().line_ids.lot_id, self.b)
        with self.assertRaises(UserError) as caught:
            order._pan_hand_over(
                "pickup", [(order.order_line, 1, {"lot_id": self.a.id})]
            )
        self.assertIn(f"SAW-A is in repair: {repair.name}", str(caught.exception))
        repair.action_repair_end()
        self.assertEqual(self.suggested(order), ["SAW-A", "SAW-B"])

    def test_counts(self):
        """One less for today, and for next month nobody knows."""
        now = fields.Datetime.now()
        self.assertEqual(self.free(self.saw, now, 1), 2)
        self.repair(self.a)
        self.assertEqual(self.free(self.saw, now, 1), 1)
        self.assertEqual(self.free(self.saw, now + 30 * DAY, 1), 2)

    def test_of_a_customer(self):
        """Somebody brings their own: that takes nothing from what we rent out."""
        theirs = self.env["stock.lot"].create(
            {"name": "THEIRS", "product_id": self.saw.id}
        )
        self.repair(theirs)
        self.assertEqual(self.free(self.saw, fields.Datetime.now(), 1), 2)

    def test_short(self):
        now = fields.Datetime.now()
        order = self.make_order(self.saw, 2, start=now, days=1, confirm=True)
        self.assertEqual(self.check_short(order), (0, 1))
        self.repair(self.a)
        self.assertEqual(self.check_short(order), (1, 0))
