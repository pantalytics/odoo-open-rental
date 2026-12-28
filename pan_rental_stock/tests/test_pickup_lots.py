# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""Which piece the counter offers."""

import time

from odoo import fields
from odoo.addons.pan_rental.tests.common import DAY
from odoo.exceptions import AccessError
from odoo.tests import Form, tagged

from .common import RentalStockCase


@tagged("post_install", "-at_install")
class TestPickupLots(RentalStockCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.c, cls.d = cls.env["stock.lot"].create(
            [{"name": name, "product_id": cls.saw.id} for name in ("SAW-C", "SAW-D")]
        )
        for lot in cls.c | cls.d:
            cls.put(cls.saw, 1, lot)
        cls.now = fields.Datetime.now().replace(microsecond=0)

    def order(self, *lots, start=0, days=1, quantity=1, confirm=True):
        order = self.make_order(
            self.saw,
            quantity,
            start=self.now + start * DAY,
            days=days,
            confirm=confirm,
        )
        if lots:
            order.order_line.pan_lot_ids = self.env["stock.lot"].union(*lots)
        return order

    def rent(self, lot, back):
        """Out and back again some days ago."""
        order = self.order(lot, start=-back - 1)
        line = order.order_line
        order._pan_hand_over(
            "pickup", [(line, 1, {"lot_id": lot.id})], self.now - (back + 1) * DAY
        )
        order._pan_hand_over(
            "return", [(line, 1, {"lot_id": lot.id})], self.now - back * DAY
        )

    def wizard(self, order):
        action = order.action_pan_pickup()
        return Form(self.env[action["res_model"]].with_context(**action["context"]))

    def offered(self, order, name="", others=()):
        """What the list under the field shows."""
        line = order.order_line[0]
        lots = self.env["stock.lot"].with_context(pan_pickup_line_id=line.id)
        domain = [("pan_pickup_line_id", "=", line.id), ("id", "not in", list(others))]
        return [name for __, name in lots.name_search(name, domain)]

    def test_order(self):
        """Its own first, then never rented, then back the longest."""
        for lot, back in ((self.a, 5), (self.b, 9), (self.c, 2)):
            self.rent(lot, back)
        order = self.order(self.c)
        self.assertEqual(self.offered(order), ["SAW-C", "SAW-D", "SAW-B", "SAW-A"])
        self.assertEqual(
            self.offered(order, others=self.c.ids), ["SAW-D", "SAW-B", "SAW-A"]
        )

    def test_never(self):
        """Not what is away, promised before the return, or gone."""
        out = self.order(self.a, days=2)
        out._pan_hand_over("pickup", [(out.order_line, 1, {"lot_id": self.a.id})])
        self.order(self.b, start=2, days=1)
        self.put(self.saw, -1, self.d)
        self.assertEqual(self.offered(self.order(self.c, days=3)), ["SAW-C"])
        # Back before the other needs it.
        self.assertEqual(self.offered(self.order(days=1, confirm=False)), ["SAW-B"])

    def test_late_piece(self):
        """It had to be back and is not."""
        late = self.order(self.a, start=-3)
        late._pan_hand_over("pickup", [(late.order_line, 1, {"lot_id": self.a.id})])
        order = self.order(self.b)
        self.assertNotIn("SAW-A", self.offered(order))

    def test_scan(self):
        """A scanner gives the number, a person a part of it."""
        order = self.order(self.a)
        self.assertEqual(self.offered(order, "SAW-B"), ["SAW-B"])
        self.assertEqual(len(self.offered(order, "saw")), 4)
        self.assertEqual(self.offered(order, "SAW-X"), [])

    def test_dialog_fills_in(self):
        """What was chosen went away: the best of the others is there already."""
        order = self.order(self.a, self.b, quantity=2)
        self.put(self.saw, -1, self.a)
        self.rent(self.c, 2)
        form = self.wizard(order)
        lots = form.save().line_ids.lot_id
        self.assertEqual(lots, self.b | self.d)
        form.save().action_apply()
        self.assertEqual(order.pan_rental_status, "return")

    def test_none_left(self):
        order = self.order(self.a)
        for lot in (self.a, self.b, self.c, self.d):
            self.put(self.saw, -1, lot)
        self.assertFalse(self.wizard(order).save().line_ids.lot_id)

    def test_two_lines(self):
        """Two lines of one product do not get the same piece."""
        order = self.make_order(self.saw, start=self.now, days=1)
        order.order_line.copy({"order_id": order.id})
        order.action_confirm()
        order.order_line._pan_set_lots(self.env["stock.lot"])
        wizard = self.wizard(order).save()
        self.assertEqual(len(wizard.line_ids.lot_id), 2)
        wizard.action_apply()

    def test_rights(self):
        order = self.order(self.a)
        order.user_id = self.salesman("lots-seller")
        other = self.salesman("lots-other")
        line = order.order_line
        lots = self.env["stock.lot"].with_user(other)
        with self.assertRaises(AccessError):
            lots.with_context(pan_pickup_line_id=line.id).name_search("")
        with self.assertRaises(AccessError):
            lots.search([("pan_pickup_line_id", "=", line.id)])
        mine = lots.with_user(order.user_id).with_context(pan_pickup_line_id=line.id)
        self.assertEqual(
            mine.name_search("", [("pan_pickup_line_id", "=", line.id)])[0][1], "SAW-A"
        )

    def test_many(self):
        """Two thousand pieces, and the counter does not wait."""
        lots = self.env["stock.lot"].create(
            [{"name": f"N{n:04}", "product_id": self.saw.id} for n in range(2000)]
        )
        self.env["stock.quant"].create(
            [
                {
                    "product_id": self.saw.id,
                    "location_id": self.shelf.id,
                    "lot_id": lot.id,
                    "quantity": 1,
                }
                for lot in lots
            ]
        )
        order = self.order(self.a)
        self.env.flush_all()
        self.env.invalidate_all()
        with self.assertQueryCount(60):
            began = time.monotonic()
            self.assertEqual(len(self.offered(order)), 100)
        self.assertLess(time.monotonic() - began, 5)

    def test_what_another_line_brought_back(self):
        """A line that is done names the number it had: the other line can get it."""
        order = self.make_order(
            self.saw,
            start=self.now,
            days=3,
            order_line=[(0, 0, {"product_id": self.saw.id}) for __ in range(2)],
            confirm=True,
        )
        first, second = order.order_line
        lot = first.pan_lot_ids
        for kind in ("pickup", "return"):
            order._pan_hand_over(kind, [(first, 1, {"lot_id": lot.id})])
        for other in (self.a | self.b | self.c | self.d) - lot:
            self.put(self.saw, -1, other)
        dialog = self.wizard(order).save()
        self.assertEqual(dialog.line_ids.order_line_id, second)
        self.assertEqual(dialog.line_ids.lot_id, lot)
