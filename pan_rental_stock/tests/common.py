# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_rental.tests.common import RentalCase


class RentalStockCase(RentalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.shelf = cls.warehouse.lot_stock_id
        cls.saw = cls.make_product(
            "Saw", {cls.day: 10}, is_storable=True, tracking="serial"
        )
        cls.a, cls.b = cls.env["stock.lot"].create(
            [{"name": name, "product_id": cls.saw.id} for name in ("SAW-A", "SAW-B")]
        )
        cls.table = cls.make_product("Table", {cls.day: 2}, is_storable=True)
        for product, quantity, lot in (
            (cls.saw, 1, cls.a),
            (cls.saw, 1, cls.b),
            (cls.table, 10, None),
        ):
            cls.put(product, quantity, lot)

    @classmethod
    def put(cls, product, quantity, lot=None):
        cls.env["stock.quant"]._update_available_quantity(
            product, cls.shelf, quantity, lot_id=lot
        )

    def on_shelf(self, product, lot=None):
        return sum(
            self.env["stock.quant"]
            ._gather(product, self.shelf, lot_id=lot)
            .filtered(lambda quant: not lot or quant.lot_id == lot)
            .mapped("quantity")
        )

    def at_customers(self, product):
        return sum(
            self.env["stock.quant"]
            ._gather(product, self.company._pan_get_rental_location())
            .mapped("quantity")
        )
