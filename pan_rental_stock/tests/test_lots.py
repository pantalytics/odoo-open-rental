# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields
from odoo.addons.pan_rental.tests.common import DAY
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import RentalStockCase


@tagged("post_install", "-at_install")
class TestLots(RentalStockCase):
    def wizard(self, order, kind):
        action = (
            order.action_pan_pickup() if kind == "pickup" else order.action_pan_return()
        )
        return Form(self.env[action["res_model"]].with_context(**action["context"]))

    def test_chosen_when_confirmed(self):
        first = self.make_order(self.saw)
        self.assertFalse(first.order_line.pan_lot_ids)
        first.action_confirm()
        second = self.make_order(self.saw, confirm=True)
        self.assertEqual(len(first.order_line.pan_lot_ids), 1)
        self.assertEqual(
            first.order_line.pan_lot_ids | second.order_line.pan_lot_ids,
            self.a | self.b,
        )
        third = self.make_order(self.saw)
        with self.assertRaises(UserError):
            third.action_confirm()

    def test_the_same_piece_again(self):
        """The other saw is with somebody else; the one that came back goes out a second time."""
        self.make_order(self.saw, confirm=True).order_line.pan_lot_ids = self.b
        order = self.make_order(self.saw, confirm=True)
        line = order.order_line
        self.wizard(order, "pickup").save().action_apply()
        self.wizard(order, "return").save().action_apply()
        self.assertEqual(line.pan_lot_ids, self.a)
        line.product_uom_qty = 2
        self.assertEqual(line.pan_lot_ids, self.a)
        self.assertFalse(order.pan_is_short)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.make_order(self.saw, confirm=True)
        wizard = self.wizard(order, "pickup")
        self.assertEqual(wizard.line_ids._records[0]["lot_id"], self.a.id)
        wizard.save().action_apply()
        self.assertEqual(line._pan_get_lots("return"), (self.a.id,))
        self.assertEqual(line._pan_get_lots("pickup"), ())

    def test_one_came_back_before_the_other_left(self):
        order = self.make_order(self.saw, 2, confirm=True)
        line = order.order_line
        wizard = self.wizard(order, "pickup")
        with wizard.line_ids.edit(1) as row:
            row.quantity = 0
        wizard.save().action_apply()
        self.wizard(order, "return").save().action_apply()
        self.assertEqual(line.pan_lot_ids, self.b)
        self.assertEqual(line._pan_get_lots("pickup"), (self.b.id,))
        self.wizard(order, "pickup").save().action_apply()
        self.assertEqual(line.pan_lot_ids, self.a | self.b)

    def test_names_in_order(self):
        """In both dialogs, whatever was chosen first."""
        order = self.make_order(self.saw, 2, confirm=True)
        order.order_line._pan_set_lots(self.b | self.a)
        for kind in ("pickup", "return"):
            wizard = self.wizard(order, kind)
            self.assertEqual(
                [row["lot_id"] for row in wizard.line_ids._records],
                [self.a.id, self.b.id],
            )
            wizard = wizard.save()
            if kind == "pickup":
                rows = wizard.line_ids
                rows[0].lot_id, rows[1].lot_id = self.b, self.a
            wizard.action_apply()

    def test_two_of_a_dozen(self):
        lots = self.env["stock.lot"].create(
            [{"name": f"SAW-{n}", "product_id": self.saw.id} for n in range(10)]
        )
        for lot in lots:
            self.put(self.saw, 1, lot)
        order = self.make_order(self.saw)
        order.order_line.product_uom_id = self.env.ref("uom.product_uom_dozen")
        order.action_confirm()
        self.assertEqual(len(order.order_line.pan_lot_ids), 12)
        wizard = self.wizard(order, "pickup")
        self.assertEqual(len(wizard.line_ids), 12)
        for index in range(2, 12):
            with wizard.line_ids.edit(index) as row:
                row.quantity = 0
        wizard.save().action_apply()
        self.assertEqual(order.order_line._pan_get_out(), 2)
        self.wizard(order, "pickup").save().action_apply()
        self.wizard(order, "return").save().action_apply()
        self.assertEqual(order.pan_rental_status, "returned")

    def test_taken_along_before_its_period(self):
        now = fields.Datetime.now()
        order = self.make_order(self.saw, start=now + 5 * DAY, days=1, confirm=True)
        self.wizard(order, "pickup").save().action_apply()
        other = (self.a | self.b) - order.order_line.pan_lot_ids
        second = self.make_order(self.saw, start=now + DAY, days=1, confirm=True)
        self.assertEqual(second.order_line.pan_lot_ids, other)
        with self.assertRaises(UserError):
            self.make_order(self.saw, start=now + DAY, days=1, confirm=True)

    def test_best_fit(self):
        """The saw that comes back just before, so that the other one stays free for long."""
        first = self.make_order(self.saw, days=2, confirm=True)
        used = first.order_line.pan_lot_ids
        second = self.make_order(self.saw, start=self.start + 2 * DAY, confirm=True)
        self.assertEqual(second.order_line.pan_lot_ids, used)

    def test_one_piece_for_the_whole_period(self):
        first = self.make_order(self.saw, days=2, confirm=True)
        second = self.make_order(
            self.saw, start=self.start + 3 * DAY, days=2, confirm=True
        )
        second.order_line.pan_lot_ids = (self.a | self.b) - first.order_line.pan_lot_ids
        order = self.make_order(self.saw, days=5)
        self.assertIn("1 asked, 0 free", order.pan_rental_warning)
        with self.assertRaises(UserError):
            order.action_confirm()

    def test_choose_another(self):
        first = self.make_order(self.saw, confirm=True)
        other = (self.a | self.b) - first.order_line.pan_lot_ids
        first.order_line.pan_lot_ids = other
        self.assertEqual(first.order_line.pan_lot_ids, other)
        # Added to it, which is what a hasty user does: the new one wins.
        first.order_line.pan_lot_ids = self.a | self.b
        self.assertEqual(first.order_line.pan_lot_ids, (self.a | self.b) - other)
        # Taken away: there has to be one.
        first.order_line.pan_lot_ids = False
        self.assertEqual(len(first.order_line.pan_lot_ids), 1)

    def test_choose_what_is_promised(self):
        first = self.make_order(self.saw, confirm=True)
        second = self.make_order(self.saw, confirm=True)
        with self.assertRaisesRegex(UserError, first.name):
            second.order_line.pan_lot_ids = first.order_line.pan_lot_ids

    def test_more_and_less(self):
        order = self.make_order(self.saw, confirm=True)
        kept = order.order_line.pan_lot_ids
        order.order_line.product_uom_qty = 2
        self.assertEqual(order.order_line.pan_lot_ids, self.a | self.b)
        order.order_line.product_uom_qty = 1
        self.assertEqual(len(order.order_line.pan_lot_ids), 1)
        self.assertTrue(kept)

    def test_period_moves_to_where_the_piece_is_taken(self):
        first = self.make_order(self.saw, confirm=True)
        second = self.make_order(self.saw, start=self.start + 10 * DAY, confirm=True)
        second.order_line.pan_lot_ids = first.order_line.pan_lot_ids
        first.write(
            {
                "pan_rental_start": self.start + 10 * DAY,
                "pan_rental_stop": self.start + 13 * DAY,
            }
        )
        self.assertFalse(first.order_line.pan_lot_ids & second.order_line.pan_lot_ids)

    def test_there_and_back(self):
        order = self.make_order(self.saw, 2, confirm=True)
        form = self.wizard(order, "pickup")
        self.assertEqual(len(form.line_ids), 2)
        form.save().action_apply()
        self.assertEqual(order.order_line.pan_handover_ids.lot_id, self.a | self.b)
        self.assertEqual(self.on_shelf(self.saw), 0)
        # One of the two comes back.
        form = self.wizard(order, "return")
        with form.line_ids.edit(0) as row:
            lot = row.lot_id
            row.quantity = 0
        form.save().action_apply()
        self.assertEqual(self.on_shelf(self.saw, lot), 0)
        self.assertEqual(self.on_shelf(self.saw), 1)
        self.wizard(order, "return").save().action_apply()
        self.assertEqual(order.pan_rental_status, "returned")
        self.assertEqual(self.on_shelf(self.saw, lot), 1)

    def test_another_at_the_counter(self):
        order = self.make_order(self.saw, confirm=True)
        other = (self.a | self.b) - order.order_line.pan_lot_ids
        form = self.wizard(order, "pickup")
        with form.line_ids.edit(0) as row:
            row.lot_id = other
        form.save().action_apply()
        self.assertEqual(order.order_line.pan_lot_ids, other)
        self.assertEqual(self.on_shelf(self.saw, other), 0)

    def test_the_promised_one_at_the_counter(self):
        first = self.make_order(self.saw, confirm=True)
        second = self.make_order(self.saw, confirm=True)
        form = self.wizard(first, "pickup")
        with form.line_ids.edit(0) as row:
            row.lot_id = second.order_line.pan_lot_ids
        with self.assertRaisesRegex(UserError, second.name):
            form.save().action_apply()

    def test_the_same_twice(self):
        order = self.make_order(self.saw, 2, confirm=True)
        form = self.wizard(order, "pickup")
        with form.line_ids.edit(0) as row:
            row.lot_id = self.a
        with form.line_ids.edit(1) as row:
            row.lot_id = self.a
        with self.assertRaises(UserError):
            form.save().action_apply()

    def test_no_or_wrong_number(self):
        order = self.make_order(self.saw, confirm=True)
        with self.assertRaisesRegex(UserError, "Which serial number"):
            order._pan_hand_over("pickup", [(order.order_line, 1, {})])
        foreign = self.env["stock.lot"].create(
            {"name": "X", "product_id": self.table.id}
        )
        with self.assertRaisesRegex(UserError, "is not a Saw"):
            order._pan_hand_over(
                "pickup", [(order.order_line, 1, {"lot_id": foreign.id})]
            )

    def test_return_what_was_not_taken(self):
        order = self.make_order(self.saw, confirm=True)
        self.wizard(order, "pickup").save().action_apply()
        other = (self.a | self.b) - order.order_line.pan_lot_ids
        with self.assertRaisesRegex(UserError, "not taken along"):
            order._pan_hand_over(
                "return", [(order.order_line, 1, {"lot_id": other.id})]
            )

    def test_batch(self):
        paint = self.make_product(
            "Cushion", {self.day: 1}, is_storable=True, tracking="lot"
        )
        red, blue = self.env["stock.lot"].create(
            [{"name": name, "product_id": paint.id} for name in ("RED", "BLUE")]
        )
        self.put(paint, 5, red)
        self.put(paint, 5, blue)
        order = self.make_order(paint, 7, confirm=True)
        form = self.wizard(order, "pickup")
        self.assertEqual(len(form.line_ids), 2)
        form.save().action_apply()
        self.assertEqual(self.on_shelf(paint), 3)
        self.wizard(order, "return").save().action_apply()
        self.assertEqual(self.on_shelf(paint, red), 5)
        self.assertEqual(self.on_shelf(paint, blue), 5)

    def test_undo(self):
        order = self.make_order(self.saw, confirm=True)
        self.wizard(order, "pickup").save().action_apply()
        lot = order.order_line.pan_lot_ids
        order.order_line.pan_handover_ids.action_undo()
        self.assertEqual(self.on_shelf(self.saw, lot), 1)
        self.assertEqual(self.at_customers(self.saw), 0)
        self.wizard(order, "pickup").save().action_apply()
        self.assertEqual(order.order_line.pan_lot_ids, lot)

    def test_undo_the_pickup_of_a_piece_that_came_back(self):
        """The next customer has it: undoing the first pick-up took it from there."""
        order = self.make_order(self.saw, 2, confirm=True)
        self.wizard(order, "pickup").save().action_apply()
        wizard = self.wizard(order, "return").save()
        wizard.line_ids.filtered(lambda line: line.lot_id == self.b).quantity = 0
        wizard.action_apply()
        following = self.make_order(self.saw, confirm=True)
        self.assertEqual(following.order_line.pan_lot_ids, self.a)
        self.wizard(following, "pickup").save().action_apply()
        pickups = order.order_line.pan_handover_ids.filtered(
            lambda handover: handover.kind == "pickup"
        )
        first = pickups.filtered(lambda handover: handover.lot_id == self.a)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            first.action_undo()
        self.assertEqual(self.on_shelf(self.saw), 0)
        self.assertEqual(self.at_customers(self.saw), 2)
        (pickups - first).action_undo()
        self.assertEqual(self.on_shelf(self.saw), 1)

    def test_copy_and_draft(self):
        order = self.make_order(self.saw, confirm=True)
        self.assertFalse(order.copy().order_line.pan_lot_ids)
        order.action_cancel()
        other = self.make_order(self.saw, 2, confirm=True)
        order.action_draft()
        with self.assertRaises(UserError):
            order.action_confirm()
        self.assertTrue(other)

    def test_document_names_the_pieces(self):
        order = self.make_order(self.saw, confirm=True)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "pan_rental.report_rental", order.ids
        )[0]
        self.assertIn(order.order_line.pan_lot_ids.name, html.decode())

    def test_short_filter_on_random_orders(self):
        """With planned deliveries, a serial number that is gone, and one that two orders have."""
        lots = self.env["stock.lot"].create(
            [{"name": f"R{n}", "product_id": self.saw.id} for n in range(6)]
        )
        for lot in lots:
            self.put(self.saw, 1, lot)
        second = self.make_product(
            "Mower", {self.day: 1}, is_storable=True, tracking="serial"
        )
        for lot in self.env["stock.lot"].create(
            [{"name": f"M{n}", "product_id": second.id} for n in range(9)]
        ):
            self.put(second, 1, lot)
        products = [self.saw, self.table, second]
        orders = self.random_orders(products, 60, 7)
        rounds = [self.check_short(orders)]
        waiting = orders.filtered("pan_can_pickup")
        mowers = waiting.order_line.filtered(
            lambda line: line.product_id == second and line.pan_lot_ids
        )
        mowers[0]._pan_set_lots(mowers[1].pan_lot_ids)
        rounds.append(self.check_short(orders))
        # Somebody takes one from the shelf.
        self.put(
            self.saw,
            -1,
            waiting.order_line.pan_lot_ids.filtered(
                lambda lot: lot.product_id == self.saw
            )[0],
        )
        rounds.append(self.check_short(orders))
        sale = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [
                    (0, 0, {"product_id": self.table.id, "product_uom_qty": 7})
                ],
            }
        )
        sale.action_confirm()
        rounds.append(self.check_short(orders))
        self.assertGreater(rounds[-1][0], rounds[0][0], rounds)
        self.assertGreater(rounds[-1][1], 0, rounds)

    def test_billing_opens_an_order(self):
        """From the invoice to the order, also one of a sale: who does only that may not read serial numbers."""
        rental = self.make_order(self.saw, confirm=True)
        sale = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [(0, 0, {"product_id": self.napkin.id})],
            }
        )
        billing = self.salesman("rental-billing", "account.group_account_invoice")
        for order in rental | sale:
            # What another user read is in the cache.
            self.env.invalidate_all()
            with Form(order.with_user(billing)) as form:
                self.assertEqual(form.partner_id, self.partner)
        self.env.invalidate_all()
        seller = self.salesman("rental-lots")
        rental.user_id = seller
        with Form(rental.with_user(seller)) as form, form.order_line.edit(0) as line:
            self.assertEqual(line.pan_lot_ids[:], self.a)

    def test_undo_gives_the_same_piece(self):
        """Moved to days on which the saw is with somebody else, and back."""
        order = self.make_order(self.saw, days=1, confirm=True)
        lot = order.order_line.pan_lot_ids
        other = self.make_order(
            self.saw, days=1, start=self.start + 7 * DAY, confirm=True
        )
        other.order_line.pan_lot_ids = lot
        before = order._pan_get_undo_state()
        week = {
            "pan_rental_start": self.start + 7 * DAY,
            "pan_rental_stop": self.start + 8 * DAY,
        }
        order.write(week)
        self.assertNotEqual(order.order_line.pan_lot_ids, lot)
        token = order._pan_offer_undo(before)["token"]
        order._pan_undo_move(token)
        self.assertEqual(order.order_line.pan_lot_ids, lot)
        # Not when that one is promised by then.
        order.write(week)
        token = order._pan_offer_undo(before)["token"]
        self.make_order(self.saw, days=1, confirm=True).order_line.pan_lot_ids = lot
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order._pan_undo_move(token)
        self.assertEqual(order.pan_rental_start, self.start + 7 * DAY)
