# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields
from odoo.addons.pan_rental.tests.common import DAY
from odoo.exceptions import UserError
from odoo.tests import Form, new_test_user, tagged

from .common import RentalStockCase


@tagged("post_install", "-at_install")
class TestWarehouse(RentalStockCase):
    """Two shops: the first has two saws and ten tables, North has nothing yet."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.north = cls.env["stock.warehouse"].create(
            {"name": "North", "code": "NRD", "company_id": cls.company.id}
        )

    def test_a_room_belongs_to_no_shop(self):
        """Short already, and it does not get shorter in the other shop. What is in stock there is a new promise."""
        room = self.make_product("Room", {self.day: 80}, pieces=2, type="service")
        order = self.make_order(room, 2, confirm=True)
        room.pan_rental_pieces = 1
        order.warehouse_id = self.north
        self.assertTrue(order.pan_is_short)
        self.assertEqual(order.warehouse_id, self.north)
        order = self.make_order(self.table, 2, confirm=True)
        with self.assertRaises(UserError):
            order.warehouse_id = self.north

    def count(self, product, warehouse):
        return product._pan_get_pieces(self.company, warehouse)[product]

    def bring_back(self, order, warehouse=None, quantity=None):
        """In the dialog; gives what the screen does next."""
        context = order.action_pan_return()["context"]
        form = Form(self.env["pan.rental.handover.wizard"].with_context(**context))
        if warehouse:
            form.warehouse_id = warehouse
        if quantity:
            with form.line_ids.edit(0) as row:
                row.quantity = quantity
        return form.save().action_apply()

    def transfer(self, product, quantity, lot=None, done=True, back=False):
        """Odoo's own internal transfer to North."""
        shelves = self.shelf, self.north.lot_stock_id
        source, target = reversed(shelves) if back else shelves
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.int_type_id.id,
                "location_id": source.id,
                "location_dest_id": target.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "product_uom_qty": quantity,
                            "location_id": source.id,
                            "location_dest_id": target.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        if done:
            picking.move_ids.quantity = 0
            picking.move_ids.move_line_ids.unlink()
            picking.move_ids.move_line_ids = [
                (
                    0,
                    0,
                    {
                        "product_id": product.id,
                        "quantity": quantity,
                        "lot_id": lot.id if lot else False,
                        "location_id": source.id,
                        "location_dest_id": target.id,
                    },
                )
            ]
            picking.move_ids.picked = True
            picking._action_done()
            self.assertEqual(picking.state, "done")
        return picking

    # ----------------------------------------------------------------------------------------------- the order

    def test_free_in_the_other_shop(self):
        order = self.make_order(self.table, 4, warehouse_id=self.north.id)
        self.assertEqual(
            order.pan_rental_warning, "Table: 4 asked, 0 free in this period."
        )
        self.assertEqual(
            order.pan_free_elsewhere, f"Table: 10 free in {self.warehouse.name}."
        )
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.action_confirm()
        # Picked up there after all: one field.
        with self.order_form(order) as form:
            form.warehouse_id = self.warehouse
            self.assertFalse(form.pan_rental_warning)
            self.assertFalse(form.pan_free_elsewhere)
        order.action_confirm()
        self.assertEqual(self.free(self.table, order=None), 6)

    def test_the_other_shop_in_this_period(self):
        self.make_order(self.table, 9, confirm=True)
        order = self.make_order(self.table, 4, warehouse_id=self.north.id)
        self.assertIn("Table: 1 free in", order.pan_free_elsewhere)
        self.make_order(self.table, 1, confirm=True)
        self.env.invalidate_all()
        self.assertFalse(order.pan_free_elsewhere)

    def test_a_salesperson_sees_it(self):
        user = self.salesman("counter2")
        order = self.make_order(
            self.saw, warehouse_id=self.north.id, user_id=user.id
        ).with_user(user)
        order.warehouse_id = self.north
        self.assertIn("Saw: 2 free in", order.pan_free_elsewhere)

    def test_one_warehouse_sees_nothing_new(self):
        self.north.active = False
        order = self.make_order(self.table, 11)
        self.assertFalse(order.pan_has_warehouses)
        self.assertFalse(order.pan_free_elsewhere)
        order.order_line.product_uom_qty = 3
        order.action_confirm()
        self.hand_over(order, "pickup")
        context = order.action_pan_return()["context"]
        form = Form(self.env["pan.rental.handover.wizard"].with_context(**context))
        self.assertFalse(form.has_warehouses)

    def test_another_shop_before_and_after_the_pickup(self):
        order = self.make_order(self.table, 4, confirm=True)
        self.transfer(self.table, 5)
        order.warehouse_id = self.north
        self.hand_over(order, "pickup")
        self.assertEqual(self.count(self.table, self.north), 5)
        self.assertEqual(self.on_shelf(self.table), 5)
        with self.assertRaisesRegex(UserError, "chosen at the return"):
            order.warehouse_id = self.warehouse

    def test_sold_goods_have_a_delivery(self):
        """That one would stay in the first shop. Confirming again makes it in the other, for what is still to go."""
        self.napkin.is_storable = True
        self.put(self.napkin, 10)
        for product in (self.table, self.napkin):
            self.env["stock.quant"]._update_available_quantity(
                product, self.north.lot_stock_id, 5
            )
        order = self.make_order(self.table, 1)
        order.order_line = [
            (0, 0, {"product_id": self.napkin.id, "product_uom_qty": 4})
        ]
        order.action_confirm()
        delivery = order.picking_ids
        delivery.move_ids.write({"quantity": 1, "picked": True})
        delivery.with_context(skip_backorder=True)._action_done()
        rest = order.picking_ids - delivery
        self.assertEqual((delivery.state, len(rest)), ("done", 1))
        seller = self.salesman("shop", "sales_team.group_sale_salesman_all_leads")
        with self.assertRaisesRegex(UserError, rest.name), self.env.cr.savepoint():
            order.with_user(seller).warehouse_id = self.north
        self.assertEqual(order.warehouse_id, self.warehouse)
        order._action_cancel()
        order.action_draft()
        order.warehouse_id = self.north
        order.action_confirm()
        self.assertEqual(rest.state, "cancel")
        new = order.picking_ids - delivery - rest
        self.assertEqual(new.location_id, self.north.lot_stock_id)
        self.assertEqual(new.move_ids.product_uom_qty, 3)
        free = self.table._pan_get_free(
            order.pan_rental_start, order.pan_rental_stop, self.company, self.north
        )
        self.assertEqual(free[self.table], 4)

    def test_what_is_held_is_looked_up_again(self):
        order = self.make_order(self.table, 4)
        order._pan_hold()
        self.assertTrue(order.pan_hold_until)
        order.warehouse_id = self.north
        self.assertFalse(order.pan_hold_until)

    # ---------------------------------------------------------------------------------- back at another shop

    def test_back_at_another_shop(self):
        order = self.make_order(self.table, 4, confirm=True)
        self.hand_over(order, "pickup")
        self.bring_back(order, self.north, 3)
        self.assertEqual(self.count(self.table, self.warehouse), 7)
        self.assertEqual(self.count(self.table, self.north), 3)
        self.bring_back(order)
        self.assertEqual(self.on_shelf(self.table), 7)
        self.assertEqual(self.at_customers(self.table), 0)
        self.assertEqual(order.pan_rental_status, "returned")
        elsewhere = order.order_line.pan_handover_ids.filtered(
            lambda handover: handover.warehouse_id == self.north
        )
        self.assertEqual(elsewhere.quantity, 3)
        self.assertIn("Table, North", order.message_ids.mapped("body")[1])
        elsewhere.action_undo()
        self.assertEqual(self.count(self.table, self.north), 0)
        self.assertEqual(self.count(self.table, self.warehouse), 10)
        self.assertEqual(self.at_customers(self.table), 3)

    def test_the_shop_of_the_user_comes_first(self):
        user = self.salesman("north", "sales_team.group_sale_salesman_all_leads")
        order = self.make_order(self.table, 4, confirm=True)
        self.hand_over(order, "pickup")
        context = order.action_pan_return()["context"]
        dialogs = self.env["pan.rental.handover.wizard"].with_user(user)
        dialogs = dialogs.with_context(**context)
        self.assertEqual(Form(dialogs).warehouse_id, self.warehouse)
        user.with_company(self.company).property_warehouse_id = self.north
        self.assertEqual(Form(dialogs).warehouse_id, self.north)
        Form(dialogs).save().action_apply()
        self.assertEqual(self.count(self.table, self.north), 4)

    def test_a_warehouse_of_another_company(self):
        other = self.env["res.company"].create({"name": "Other"})
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", other.id)])
        order = self.make_order(self.table, 4, confirm=True)
        self.hand_over(order, "pickup")
        extra = {"warehouse_id": warehouse.id}
        with self.assertRaisesRegex(UserError, "of this company"):
            order._pan_hand_over("return", [(order.order_line, 4, extra)])

    def test_a_serial_number_follows(self):
        order = self.make_order(self.saw, confirm=True)
        lot = order.order_line.pan_lot_ids
        self.hand_over(order, "pickup")
        self.bring_back(order, self.north)
        self.assertEqual(self.count(self.saw, self.north).lots, {lot.id})
        there = self.make_order(self.saw, confirm=True, warehouse_id=self.north.id)
        self.assertEqual(there.order_line.pan_lot_ids, lot)
        here = self.make_order(self.saw, confirm=True)
        self.assertEqual(here.order_line.pan_lot_ids, (self.a | self.b) - lot)

    def test_somebody_counted_on_it(self):
        """The next customer of this shop gets another saw, and when there is none the order is short: said at once."""
        order = self.make_order(self.saw, confirm=True)
        lot = order.order_line.pan_lot_ids
        self.hand_over(order, "pickup")
        later = self.start + 5 * DAY
        first = self.make_order(self.saw, start=later, confirm=True)
        first.order_line.pan_lot_ids = lot
        self.assertEqual(first.order_line.pan_lot_ids, lot)
        self.assertEqual(
            self.bring_back(order, self.north)["type"], "ir.actions.act_window_close"
        )
        other = (self.a | self.b) - lot
        self.assertEqual(first.order_line.pan_lot_ids, other)
        self.assertFalse(first.pan_is_short)

        again = self.make_order(self.saw, confirm=True)
        self.assertEqual(again.order_line.pan_lot_ids, other)
        self.hand_over(again, "pickup")
        action = self.bring_back(again, self.north)
        self.assertEqual(action["tag"], "display_notification")
        self.assertIn(first.name, action["params"]["message"])
        self.assertFalse(first.order_line.pan_lot_ids)
        self.assertTrue(first.pan_is_short)
        # Both saws are promised in North now, and never twice.
        north = self.make_order(
            self.saw, 2, start=later, confirm=True, warehouse_id=self.north.id
        )
        self.assertEqual(north.order_line.pan_lot_ids, self.a | self.b)
        short = [("pan_is_short", "=", True), ("id", "in", (first | north).ids)]
        self.assertEqual(self.env["sale.order"].search(short), first)

    def test_lost_while_it_is_promised(self):
        """As when it goes to another shop: the next customer gets another saw, or the user hears whose order is
        short."""
        orders = [self.make_order(self.saw, confirm=True) for __ in range(2)]
        later = self.make_order(self.saw, start=self.start + 5 * DAY, confirm=True)
        actions = []
        for order in orders:
            lot = order.order_line.pan_lot_ids
            later.order_line.pan_lot_ids = lot
            self.hand_over(order, "pickup")
            context = order.action_pan_return()["context"]
            form = Form(self.env["pan.rental.handover.wizard"].with_context(**context))
            with form.line_ids.edit(0) as row:
                row.lost = 1
            actions.append(form.save().action_apply())
            self.assertNotIn(lot, later.order_line.pan_lot_ids)
        self.assertEqual(actions[0]["type"], "ir.actions.act_window_close")
        self.assertIn(later.name, actions[1]["params"]["message"])
        self.assertTrue(later.pan_is_short)

    def test_undo_when_it_is_promised_there(self):
        order = self.make_order(self.table, 4, confirm=True)
        self.hand_over(order, "pickup")
        self.bring_back(order, self.north)
        there = self.make_order(
            self.table,
            4,
            start=self.start + 30 * DAY,
            confirm=True,
            warehouse_id=self.north.id,
        )
        action = order.order_line.pan_handover_ids.filtered(
            lambda handover: handover.kind == "return"
        ).action_undo()
        self.assertIn(there.name, action["params"]["message"])
        self.assertTrue(there.pan_is_short)

    # ------------------------------------------------------------------------------------ an internal transfer

    def test_a_transfer(self):
        self.transfer(self.table, 4)
        self.assertEqual(self.count(self.table, self.warehouse), 6)
        self.assertEqual(self.count(self.table, self.north), 4)
        # On its way it is free in neither.
        self.transfer(self.table, 2, done=False)
        now = fields.Datetime.now()
        for warehouse, free in ((self.warehouse, 4), (self.north, 4)):
            found = self.table._pan_get_free(
                now + 2 * DAY, now + 3 * DAY, self.company, warehouse
            )
            self.assertEqual(found[self.table], free)

    def test_a_transfer_of_a_promised_saw(self):
        order = self.make_order(self.saw, confirm=True)
        lot = order.order_line.pan_lot_ids
        user = new_test_user(
            self.env,
            "keeper",
            groups="base.group_user,stock.group_stock_user",
            company_id=self.company.id,
            company_ids=[(6, 0, self.company.ids)],
        )
        self.env = self.env(user=user)
        self.transfer(self.saw, 1, lot)
        self.assertEqual(order.order_line.pan_lot_ids, (self.a | self.b) - lot)
        self.transfer(self.saw, 1, order.sudo().order_line.pan_lot_ids)
        self.assertFalse(order.order_line.pan_lot_ids)
        self.assertTrue(order.pan_is_short)
        # Back on the shelf: the next change of the order gives it one again.
        self.transfer(self.saw, 1, lot, back=True)
        order._pan_choose_pieces()
        self.assertEqual(order.order_line.pan_lot_ids, lot)

    def test_paper_says_which_shop(self):
        order = self.make_order(self.table, 1, warehouse_id=self.north.id)
        html = self.env["ir.qweb"]._render(
            "pan_rental.report_rental", {"docs": order, "doc_ids": order.ids}
        )
        self.assertIn("North", str(html))
