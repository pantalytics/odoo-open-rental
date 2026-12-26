# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields
from odoo.addons.pan_rental.tests.common import DAY
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged

from .common import RentalStockCase


@tagged("post_install", "-at_install")
class TestRentalStock(RentalStockCase):
    def last(self, order, kind):
        return self.env["pan.rental.handover"].search(
            [("order_id", "=", order.id), ("kind", "=", kind)], limit=1
        )

    def sell(self, product, quantity, confirm=True):
        product.sale_ok = True
        order = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "company_id": self.company.id,
                "order_line": [
                    (0, 0, {"product_id": product.id, "product_uom_qty": quantity})
                ],
            }
        )
        if confirm:
            order.action_confirm()
        return order

    def test_there_and_back(self):
        value = self.table.total_value
        order = self.make_order(self.table, 4, confirm=True)
        self.assertFalse(order.picking_ids)
        self.assertEqual(self.on_shelf(self.table), 10)
        self.hand_over(order, "pickup")
        self.assertEqual(self.on_shelf(self.table), 6)
        self.assertEqual(self.at_customers(self.table), 4)
        self.assertEqual(self.table.qty_available, 6)
        self.assertEqual(self.table.pan_rental_stock_pieces, 10)
        self.assertEqual(self.table.total_value, value)
        self.hand_over(order, "return", 3)
        self.assertEqual(self.on_shelf(self.table), 9)
        self.hand_over(order, "return")
        self.assertEqual(self.on_shelf(self.table), 10)
        self.assertEqual(self.at_customers(self.table), 0)
        self.assertEqual(order.pan_rental_status, "returned")

    def test_undo(self):
        order = self.make_order(self.table, 4, confirm=True)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return", 3)
        self.last(order, "return").action_undo()
        self.assertEqual(
            (self.on_shelf(self.table), self.at_customers(self.table)), (6, 4)
        )
        self.last(order, "pickup").action_undo()
        self.assertEqual(
            (self.on_shelf(self.table), self.at_customers(self.table)), (10, 0)
        )

    def test_not_on_the_shelf(self):
        order = self.make_order(self.table, 8, confirm=True)
        self.env["stock.quant"]._update_available_quantity(self.table, self.shelf, -5)
        self.assertTrue(order.pan_is_short)
        with self.assertRaisesRegex(UserError, "5 free"), self.env.cr.savepoint():
            self.hand_over(order, "pickup")
        # Its period is there, nobody else is waiting: then the shelf decides.
        now = fields.Datetime.now()
        self.env.cr.execute(
            "UPDATE sale_order SET pan_rental_start = %s WHERE id = %s", [now, order.id]
        )
        self.env.invalidate_all()
        with self.assertRaisesRegex(UserError, "5 in"), self.env.cr.savepoint():
            self.hand_over(order, "pickup")
        self.assertEqual(order.order_line.qty_delivered, 0)
        self.hand_over(order, "pickup", 5)
        self.assertEqual(self.on_shelf(self.table), 0)

    def test_undo_of_a_return_that_is_sold(self):
        order = self.make_order(self.table, 4, confirm=True)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.env["stock.quant"]._update_available_quantity(self.table, self.shelf, -10)
        with self.assertRaises(UserError):
            self.last(order, "return").action_undo()

    def test_from_the_place_it_lies(self):
        rack = self.env["stock.location"].create(
            {
                "name": "Rack",
                "location_id": self.shelf.id,
                "company_id": self.company.id,
            }
        )
        stool = self.make_product("Stool", {self.day: 1}, is_storable=True)
        self.env["stock.quant"]._update_available_quantity(stool, rack, 5)
        order = self.make_order(stool, 5, confirm=True)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertEqual(
            self.env["stock.quant"]._get_available_quantity(stool, rack, strict=True), 5
        )

    def test_free_follows_stock(self):
        self.assertFalse(self.make_order(self.table, 10).pan_rental_warning)
        order = self.make_order(self.table, 11)
        self.assertIn("11 asked, 10 free", order.pan_rental_warning)
        self.put(self.table, 1)
        self.env.invalidate_all()
        self.assertFalse(order.pan_rental_warning)

    def test_away_is_still_ours(self):
        """Next month's tables are with a customer now. They count."""
        order = self.make_order(self.table, 10, confirm=True)
        now = fields.Datetime.now()
        order.write({"pan_rental_start": now - DAY, "pan_rental_stop": now + DAY})
        self.hand_over(order, "pickup")
        self.make_order(self.table, 10, confirm=True)
        with self.assertRaises(UserError):
            self.make_order(self.table, 1, start=now, days=1, confirm=True)

    def test_per_warehouse(self):
        other = self.env["stock.warehouse"].create(
            {"name": "North", "code": "NRD", "company_id": self.company.id}
        )
        order = self.make_order(self.table, 1, warehouse_id=other.id)
        self.assertIn("0 free", order.pan_rental_warning)
        self.make_order(self.table, 10, confirm=True)
        self.env["stock.quant"]._update_available_quantity(
            self.table, other.lot_stock_id, 1
        )
        self.env.invalidate_all()
        order.action_confirm()
        with self.assertRaises(UserError):
            order.warehouse_id = self.warehouse

    def test_short_over_two_warehouses(self):
        """Without Inventory the pieces are there for the whole company: an order in another warehouse has them too."""
        other = self.env["stock.warehouse"].create(
            {"name": "North", "code": "NRD", "company_id": self.company.id}
        )
        tent = self.make_product("Tent", {self.day: 100}, pieces=3, type="consu")
        order = self.make_order(tent, 2, confirm=True)
        self.make_order(tent, 1, confirm=True, warehouse_id=other.id)
        short = [("pan_is_short", "=", True), ("id", "=", order.id)]
        self.assertFalse(self.env["sale.order"].search(short))
        tent.pan_rental_pieces = 2
        self.assertTrue(order.pan_is_short)
        self.assertEqual(self.env["sale.order"].search(short), order)

    def test_sold_while_promised(self):
        order = self.make_order(self.table, 8, confirm=True)
        self.assertFalse(order.pan_is_short)
        self.sell(self.table, 5)
        self.env.invalidate_all()
        self.assertTrue(order.pan_is_short)

    def test_rented_and_sold_on_one_order(self):
        self.table.sale_ok = True
        order = self.make_order(self.table, 2)
        order.order_line = [
            (
                0,
                0,
                {
                    "product_id": self.table.id,
                    "product_uom_qty": 3,
                    "pan_is_rental": False,
                },
            )
        ]
        order.action_confirm()
        rented, sold = order.order_line
        self.assertEqual(rented.qty_delivered_method, "pan_rental")
        self.assertEqual(sold.qty_delivered_method, "stock_move")
        self.assertEqual(order.picking_ids.move_ids.product_uom_qty, 3)
        self.assertFalse(rented.display_qty_widget)
        self.hand_over(order, "pickup")
        self.assertEqual((rented.qty_delivered, sold.qty_delivered), (2, 0))

    def test_more_after_confirming_gives_no_delivery(self):
        order = self.make_order(self.table, 2, confirm=True)
        order.order_line.product_uom_qty = 4
        self.assertFalse(order.picking_ids)

    def test_invoice_has_no_cost_of_goods(self):
        self.table.categ_id = self.env["product.category"].create(
            {"name": "Real", "property_valuation": "real_time"}
        )
        self.table.standard_price = 50
        order = self.make_order(self.table, 2, confirm=True)
        self.hand_over(order, "pickup")
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertFalse(
            invoice.line_ids.filtered(lambda line: line.display_type == "cogs")
        )

    def test_counted_after_the_pickup(self):
        """Inventory came later: what comes back is found."""
        tent = self.make_product("Tent", {self.day: 5}, pieces=3)
        order = self.make_order(tent, 2, confirm=True)
        self.hand_over(order, "pickup")
        tent.is_storable = True
        self.put(tent, 1)
        self.assertEqual(tent._pan_get_pieces(self.company, self.warehouse)[tent], 3)
        self.hand_over(order, "return")
        self.assertEqual(self.on_shelf(tent), 3)
        self.assertEqual(tent._pan_get_pieces(self.company, self.warehouse)[tent], 3)

    def test_goods_without_stock(self):
        order = self.make_order(self.drill, 2, confirm=True)
        self.hand_over(order, "pickup")
        self.hand_over(order, "return")
        self.assertFalse(order.order_line.pan_handover_ids.move_ids)

    def test_dozens(self):
        order = self.make_order(self.table, 1)
        order.order_line.product_uom_id = self.env.ref("uom.product_uom_dozen")
        self.assertIn("12 asked, 10 free", order.pan_rental_warning)
        self.put(self.table, 2)
        self.env.invalidate_all()
        order.action_confirm()
        self.hand_over(order, "pickup")
        self.assertEqual(self.on_shelf(self.table), 0)

    def test_five_of_a_dozen(self):
        self.put(self.table, 2)
        order = self.make_order(self.table, 1)
        order.order_line.product_uom_id = self.env.ref("uom.product_uom_dozen")
        order.action_confirm()
        self.hand_over(order, "pickup", 5)
        self.assertEqual(self.on_shelf(self.table), 7)
        self.assertEqual(self.table.pan_rental_stock_pieces, 12)
        self.hand_over(order, "pickup")
        self.assertEqual(self.on_shelf(self.table), 0)
        self.hand_over(order, "return")
        self.assertEqual(self.on_shelf(self.table), 12)
        self.assertEqual(order.pan_rental_status, "returned")

    def test_billing_user(self):
        """Who only makes invoices may not read serial numbers, and still writes the lines of a normal order."""
        user = new_test_user(
            self.env,
            "billing",
            groups="base.group_user,account.group_account_invoice",
            company_id=self.company.id,
            company_ids=[(6, 0, self.company.ids)],
        )
        order = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [(0, 0, {"product_id": self.napkin.id})],
            }
        )
        self.env.flush_all()
        self.env.invalidate_all()
        order.order_line.with_user(user).write({"name": "Napkins"})
        self.assertEqual(order.order_line.name, "Napkins")

    def test_location_inside_a_warehouse(self):
        place = self.company._pan_get_rental_location()
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.company.pan_rental_location_id = self.shelf
        order = self.make_order(self.table, 4, confirm=True)
        self.hand_over(order, "pickup")
        # Moved later, on the location itself.
        place.location_id = self.shelf
        self.env.invalidate_all()
        self.assertEqual(self.table.pan_rental_stock_pieces, 10)

    def test_salesperson(self):
        user = self.salesman("counter")
        order = self.make_order(self.saw, user_id=user.id).with_user(user)
        order.action_confirm()
        self.env = self.env(user=user)
        self.hand_over(order.with_env(self.env), "pickup")
        self.hand_over(order.with_env(self.env), "return")
        self.assertEqual(order.pan_rental_status, "returned")

    def test_not_coming_back(self):
        order = self.make_order(self.table, 4, confirm=True)
        self.hand_over(order, "pickup")
        wizard = Form(
            self.env["pan.rental.handover.wizard"].with_context(
                **order.action_pan_return()["context"]
            )
        )
        with wizard.line_ids.edit(0) as row:
            row.lost = 1
            self.assertEqual(row.quantity, 3)
        wizard.save().action_apply()
        self.assertEqual(order.pan_rental_status, "returned")
        self.assertEqual(self.on_shelf(self.table), 9)
        self.assertEqual(self.table.pan_rental_stock_pieces, 9)
        self.last(order, "lost").action_undo()
        self.assertEqual(self.table.pan_rental_stock_pieces, 10)
        self.hand_over(order, "return")
        self.assertEqual(self.on_shelf(self.table), 10)

    def test_serial_number_that_does_not_come_back(self):
        order = self.make_order(self.saw, confirm=True)
        lot = order.order_line.pan_lot_ids
        self.hand_over(order, "pickup")
        wizard = Form(
            self.env["pan.rental.handover.wizard"].with_context(
                **order.action_pan_return()["context"]
            )
        )
        with wizard.line_ids.edit(0) as row:
            row.lost = 1
        wizard.save().action_apply()
        self.assertEqual(self.last(order, "lost").lot_id, lot)
        self.assertEqual(self.saw.pan_rental_stock_pieces, 1)
        self.assertFalse(order.pan_can_return)
        moves = self.env["stock.move.line"].search([("lot_id", "=", lot.id)])
        self.assertEqual(moves[-1:].state, "done")
        self.assertGreaterEqual(len(moves), 2)
        second = self.make_order(self.saw, confirm=True)
        self.assertNotIn(lot, second.order_line.pan_lot_ids)
        with self.assertRaises(UserError):
            self.make_order(self.saw, confirm=True)

    def test_none_in_stock(self):
        lamp = self.make_product("Lamp", {self.day: 5}, is_storable=True)
        order = self.make_order(lamp)
        self.assertEqual(order.pan_rental_warning, "Lamp: there are none.")
        self.assertEqual(order.action_pan_set_pieces()["res_model"], "stock.quant")
        user = self.salesman("nostock", "sales_team.group_sale_salesman_all_leads")
        self.assertFalse(order.with_user(user).pan_none_product_id)

    def test_track_inventory_says_what_happens(self):
        rope = self.make_product("Rope", {self.day: 1}, pieces=5)
        with (
            self.assertLogs("odoo.tests.form.onchange", "WARNING") as logs,
            Form(rope.product_tmpl_id) as form,
        ):
            form.is_storable = True
        self.assertIn("Put the 5 pieces in stock", logs.output[0])

    def test_serial_numbers_away(self):
        order = self.make_order(self.saw, 2, confirm=True)
        line = order.order_line
        self.assertFalse(line.pan_lot_out_ids)
        self.hand_over(order, "pickup")
        self.assertEqual(line.pan_lot_out_ids, line.pan_lot_ids)
        self.last(order, "pickup").action_undo()
        self.assertEqual(len(line.pan_lot_out_ids), 1)
