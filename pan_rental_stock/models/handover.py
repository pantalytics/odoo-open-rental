# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models
from odoo.addons.pan_rental.tools import format_quantity
from odoo.exceptions import UserError


class RentalHandover(models.Model):
    _inherit = "pan.rental.handover"

    lot_id = fields.Many2one(
        "stock.lot", string="Lot/Serial Number", readonly=True, index="btree_not_null"
    )
    warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Warehouse",
        readonly=True,
        help="Where it was picked up or brought back.",
    )
    move_ids = fields.One2many("stock.move", "pan_handover_id", readonly=True)

    def _pan_describe(self):
        text = super()._pan_describe()
        if self.lot_id:
            text = f"{text} ({self.lot_id.name})"
        return f"{text}, {self.warehouse_id.name}" if self._pan_is_elsewhere() else text

    def _pan_is_elsewhere(self):
        """Brought back to another shop than where the order is from."""
        self.ensure_one()
        return bool(self.warehouse_id) and (
            self.warehouse_id != self.order_id.warehouse_id
        )

    def _pan_get_shelf(self):
        warehouse = self.warehouse_id or self.order_id.warehouse_id
        if not warehouse:
            raise UserError(self.env._("%s has no warehouse.", self.order_id.name))
        return warehouse.lot_stock_id

    def _pan_move_out(self):
        """From the shelf to the customer."""
        self.ensure_one()
        if not self.product_id.is_storable:
            return
        self._pan_move(
            self._pan_get_shelf(),
            self.company_id._pan_get_rental_location(),
            self.quantity,
        )

    def _pan_get_own_moves(self):
        """What moved for the same piece of the same order line."""
        own = self.order_line_id.pan_handover_ids.filtered(
            lambda handover: handover.lot_id == self.lot_id and handover != self
        )
        return own.move_ids.move_line_ids.filtered(lambda line: line.state == "done")

    def _pan_count_there(self):
        """How many of them Inventory has at the customer."""
        place = self.company_id._pan_get_rental_location()
        lines = self._pan_get_own_moves()
        to_place = lines.filtered(lambda line: line.location_dest_id == place)
        from_place = lines.filtered(lambda line: line.location_id == place)
        return sum(to_place.mapped("quantity_product_uom")) - sum(
            from_place.mapped("quantity_product_uom")
        )

    def _pan_move_back(self):
        """To the shelf it came from."""
        self.ensure_one()
        place = self.company_id._pan_get_rental_location()
        there, lines = self._pan_count_there(), self._pan_get_own_moves()
        if not self.product_id.is_storable and not there:
            return
        shelf = self._pan_get_shelf()
        origin = lines.filtered(
            lambda line: (
                line.location_dest_id == place and line.location_id.usage == "internal"
            )
        ).location_id
        if (
            len(origin) == 1
            and origin.active
            and origin.parent_path.startswith(shelf.parent_path)
        ):
            shelf = origin
        unit = self.product_id.uom_id
        quantity = self.quantity
        known = max(min(quantity, there), 0.0)
        if unit.compare(known, 0) > 0:
            self._pan_move(place, shelf, known)
        if unit.compare(quantity - known, 0) > 0:
            # Picked up before these goods were counted in stock: now they are found.
            lost = self.product_id.with_company(
                self.company_id
            ).property_stock_inventory
            self._pan_move(lost, shelf, quantity - known)

    def _pan_move_lost(self):
        """Out of stock. The serial number keeps its history."""
        self.ensure_one()
        there = self._pan_count_there()
        quantity = min(self.quantity, there)
        if self.product_id.uom_id.compare(quantity, 0) > 0:
            lost = self.product_id.with_company(self.company_id)
            self._pan_move(
                self.company_id._pan_get_rental_location(),
                lost.property_stock_inventory,
                quantity,
            )

    def _pan_take_off(self, sign=1):
        # What Inventory counts goes out of stock with a move.
        if self.product_id.is_storable:
            return None
        return super()._pan_take_off(sign)

    def _pan_get_still_out(self):
        # This very piece: another one that is still out does not make up for it.
        out = self.order_line_id._pan_get_lots_out().get(self.lot_id, 0.0)
        return min(super()._pan_get_still_out(), out)

    def _pan_get_short_others(self):
        """Also in the shop it was brought back to: from there it is gone again."""
        others = super()._pan_get_short_others()
        if not self._pan_is_elsewhere():
            return others
        return others | self.order_id._pan_get_short_at(
            self.warehouse_id, self.product_id
        )

    def _pan_undo(self):
        moves = self.move_ids.filtered(lambda move: move.state == "done")
        result = super()._pan_undo()
        for line in moves.move_line_ids:
            self._pan_move(
                line.location_dest_id,
                line.location_id,
                line.quantity_product_uom,
                exact=True,
            )
        return result

    def _pan_move(self, source, target, quantity, exact=False):
        """One done stock move, refused when the goods are not there."""
        self.ensure_one()
        product = self.product_id.sudo().with_company(self.company_id)
        taken = []
        if source.usage == "internal" and product.is_storable:
            left = quantity
            quants = (
                self.env["stock.quant"]
                .sudo()
                ._gather(product, source, lot_id=self.lot_id or None, strict=False)
            )
            for quant in quants:
                if (
                    quant.quantity <= 0
                    or quant.location_id.usage != "internal"
                    or (self.lot_id and quant.lot_id != self.lot_id)
                    or (exact and quant.location_id != source)
                ):
                    continue
                part = min(left, quant.quantity)
                taken.append(
                    (quant.location_id, quant.package_id, quant.owner_id, part)
                )
                left -= part
                if product.uom_id.compare(left, 0) <= 0:
                    break
            if product.uom_id.compare(left, 0) > 0:
                raise UserError(
                    self.env._(
                        "%(product)s: %(count)s in %(place)s.",
                        product=self._pan_describe(),
                        count=format_quantity(
                            self.env, product.uom_id.round(quantity - left)
                        ),
                        place=source.sudo().complete_name,
                    )
                )
        else:
            nobody = self.env["res.partner"]
            taken = [(source, self.env["stock.package"], nobody, quantity)]
        move = (
            self.env["stock.move"]
            .sudo()
            .with_company(self.company_id)
            .create(
                {
                    "origin": self.order_id.name,
                    "inventory_name": self.order_id.name,
                    "company_id": self.company_id.id,
                    "partner_id": self.partner_id.id,
                    "product_id": product.id,
                    "product_uom": product.uom_id.id,
                    "product_uom_qty": quantity,
                    "location_id": source.id,
                    "location_dest_id": target.id,
                    "pan_handover_id": self.id,
                    "picked": True,
                    "move_line_ids": [
                        (
                            0,
                            0,
                            {
                                "product_id": product.id,
                                "product_uom_id": product.uom_id.id,
                                "quantity": part,
                                "location_id": place.id,
                                "location_dest_id": target.id,
                                "package_id": package.id,
                                "owner_id": owner.id,
                                "lot_id": self.lot_id.id,
                            },
                        )
                        for place, package, owner, part in taken
                    ],
                }
            )
        )
        move._action_done()
        return move
