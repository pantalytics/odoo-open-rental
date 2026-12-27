# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import RentalStockCase


@tagged("post_install", "-at_install")
class TestSet(RentalStockCase):
    def test_a_set_with_a_quotation_template(self):
        """What goes together without a kit: a template with the parts, of which one has the price and the others a
        rental price of 0. Each part is counted, picked up and brought back."""
        self.env.user.group_ids += self.env.ref(
            "sale_management.group_sale_order_template"
        )
        tent = self.make_product("Party Tent", {self.day: 100}, is_storable=True)
        pole = self.make_product("Pole", {self.day: 0}, is_storable=True)
        self.put(tent, 2)
        self.put(pole, 15)
        template = self.env["sale.order.template"].create(
            {
                "name": "Party tent, complete",
                "sale_order_template_line_ids": [
                    (0, 0, {"product_id": tent.id, "product_uom_qty": 1}),
                    (0, 0, {"product_id": pole.id, "product_uom_qty": 8}),
                    (0, 0, {"product_id": self.saw.id, "product_uom_qty": 1}),
                ],
            }
        )
        orders = self.env["sale.order"]
        for __ in range(2):
            with self.order_form() as form:
                form.partner_id = self.partner
                form.pan_rental_start = self.start
                form.pan_rental_stop = self.start.replace(day=15)
                form.sale_order_template_id = template
            orders |= form.save()
        first, second = orders
        self.assertEqual(first.amount_untaxed, 110)
        first.action_confirm()
        # A second tent is there, not its poles.
        self.assertEqual(
            second.pan_rental_warning, "Pole: 8 asked, 7 free in this period."
        )
        with self.assertRaises(UserError), self.env.cr.savepoint():
            second.action_confirm()
        self.hand_over(first, "pickup")
        self.assertEqual(self.on_shelf(pole), 7)
        self.assertEqual(self.on_shelf(self.saw), 1)
        self.hand_over(first, "return")
        self.assertEqual(self.on_shelf(pole), 15)
