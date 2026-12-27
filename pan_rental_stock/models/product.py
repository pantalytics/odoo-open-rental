# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta
from typing import NamedTuple

from odoo import api, fields, models
from odoo.addons.pan_rental.tools import Use, format_quantity
from odoo.fields import Domain


class Pieces(float):
    """How many pieces there are, and which, for goods with a serial number."""

    lots = frozenset()


class Gap(NamedTuple):
    away: bool
    size: float
    name: str


class ProductTemplate(models.Model):
    _inherit = "product.template"

    pan_rental_stock_pieces = fields.Float(
        string="Pieces",
        compute="_compute_pan_rental_stock_pieces",
        digits="Product Unit",
        help="On hand, and at customers.",
    )

    @api.onchange("is_storable")
    def _onchange_pan_is_storable(self):
        """The number somebody typed is not used any more."""
        if (
            self.is_storable
            and not self._origin.is_storable
            and self.pan_rent_ok
            and self.pan_rental_pieces
        ):
            pieces = format_quantity(self.env, self.pan_rental_pieces)
            return {
                "warning": {
                    "title": self.env._("Pieces for Rent"),
                    "message": self.env._(
                        "From now on stock says how many there are. Put the %s pieces in stock.",
                        pieces,
                    ),
                }
            }
        return None

    @api.depends("product_variant_ids.pan_rental_stock_pieces")
    @api.depends_context("company")
    def _compute_pan_rental_stock_pieces(self):
        for template in self:
            template.pan_rental_stock_pieces = sum(
                template.product_variant_ids.mapped("pan_rental_stock_pieces")
            )


class ProductProduct(models.Model):
    _inherit = "product.product"

    pan_rental_stock_pieces = fields.Float(
        string="Pieces",
        compute="_compute_pan_rental_stock_pieces",
        digits="Product Unit",
        help="On hand, and at customers.",
    )

    @api.depends("is_storable", "stock_quant_ids.quantity")
    @api.depends_context("company")
    def _compute_pan_rental_stock_pieces(self):
        pieces = self.filtered("is_storable")._pan_get_pieces(self.env.company)
        for product in self:
            product.pan_rental_stock_pieces = pieces.get(product) or 0.0

    def _pan_may_set_pieces(self):
        if not self.is_storable:
            return super()._pan_may_set_pieces()
        return self.env.user.has_group("stock.group_stock_user")

    def _pan_action_set_pieces(self):
        if not self.is_storable:
            return super()._pan_action_set_pieces()
        return self.action_open_quants()

    # -------------------------------------------------------------------------------------------------- free

    def _pan_is_in_shop(self):
        return self.is_storable

    def _pan_get_pieces(self, company, warehouse=False):
        """Goods with stock: what is in the warehouse, plus what customers have of it. Nobody types that number."""
        stored = self.filtered("is_storable")
        pieces = super(ProductProduct, self - stored)._pan_get_pieces(
            company, warehouse
        )
        if not stored:
            return pieces
        location = (
            [("location_id", "child_of", warehouse.view_location_id.id)]
            if warehouse
            else [("location_id.warehouse_id", "!=", False)]
        )
        # What customers have is counted from the orders, also when somebody moved its location into a warehouse.
        rented = company.sudo().pan_rental_location_id
        if rented:
            location += ["!", ("location_id", "child_of", rented.id)]
        lots = {product: set() for product in stored}
        counts = dict.fromkeys(stored, 0.0)
        for product, lot, quantity in (
            self.env["stock.quant"]
            .sudo()
            ._read_group(
                [
                    ("product_id", "in", stored.ids),
                    ("company_id", "=", company.id),
                    ("location_id.usage", "=", "internal"),
                    *location,
                ],
                ["product_id", "lot_id"],
                ["quantity:sum"],
            )
        ):
            counts[product] += quantity
            if lot and quantity > 0:
                lots[product].add(lot.id)
        lines = self.env["sale.order.line"].sudo()
        for line in lines.search(
            Domain(
                [
                    ("product_id", "in", stored.ids),
                    ("company_id", "=", company.id),
                    ("pan_qty_out", ">", 0),
                ]
            )
            & lines._pan_get_warehouse_domain(warehouse)
        ):
            counts[line.product_id] += line._pan_get_out()
            lots[line.product_id].update(line._pan_get_lots("return"))
        for product in stored:
            pieces[product] = Pieces(counts[product])
            pieces[product].lots = frozenset(lots[product])
        return pieces

    @api.model
    def _pan_get_away_domain(self, company, warehouse=False):
        return super()._pan_get_away_domain(company, warehouse) & self.env[
            "sale.order.line"
        ]._pan_get_warehouse_domain(warehouse)

    def _pan_get_away(self, start, stop, company, warehouse=False):
        stored = self.filtered("is_storable")
        away = super(ProductProduct, self - stored)._pan_get_away(start, stop, company)
        away.update(
            super(ProductProduct, stored)._pan_get_away(start, stop, company, warehouse)
        )
        for move in stored._pan_get_deliveries(stop, company, warehouse):
            away[move.product_id.with_env(self.env)].append(
                Use(
                    move.date,
                    datetime.max,
                    move.product_qty,
                    self.env["sale.order"],
                    tuple(move.lot_ids.ids),
                )
            )
        return away

    def _pan_get_deliveries(self, stop, company, warehouse=False):
        """Goods that are planned to leave for good, because they are sold for example."""
        if not self:
            return self.env["stock.move"]
        warehouses = warehouse or self.env["stock.warehouse"].sudo().search(
            [("company_id", "=", company.id)]
        )
        places = warehouses.sudo().view_location_id.ids
        return (
            self.env["stock.move"]
            .sudo()
            .search(
                [
                    ("product_id", "in", self.ids),
                    ("company_id", "=", company.id),
                    (
                        "state",
                        "in",
                        ("waiting", "confirmed", "partially_available", "assigned"),
                    ),
                    ("date", "<", stop),
                    ("location_id", "child_of", places),
                    "!",
                    ("location_dest_id", "child_of", places),
                ]
            )
        )

    def _pan_get_free_lots(self, pieces, away, start, stop, order=None):
        """The serial numbers that are free all the time, for one product: ``{lot id: [Use]}`` with what else each
        does."""
        self.ensure_one()
        begin = start - timedelta(hours=self.sudo().pan_preparation_hours)
        uses = {lot: [] for lot in getattr(pieces, "lots", ())}
        busy = set()
        for use in self._pan_drop_own(away, order):
            for lot in use.lots:
                if lot in uses:
                    uses[lot].append(use)
                if use.start < stop and use.stop > begin:
                    busy.add(lot)
        return {lot: rest for lot, rest in uses.items() if lot not in busy}

    def _pan_count_free(self, pieces, away, start, stop, order=None):
        free = super()._pan_count_free(pieces, away, start, stop, order)
        if free is None or not (self.is_storable and self.tracking == "serial"):
            return free
        # Two pieces that are each free half of the time are not one piece.
        return min(free, len(self._pan_get_free_lots(pieces, away, start, stop, order)))

    def _pan_sort_lots(self, free, start, stop):
        """The piece that fits best first: the smallest hole around it, so that others stay free for long."""
        soon = start <= fields.Datetime.now() + timedelta(hours=1)
        lots = self.env["stock.lot"].sudo().browse(free)
        shelf = set(
            self.env["stock.quant"]
            .sudo()
            .search(
                [
                    ("lot_id", "in", lots.ids),
                    ("quantity", ">", 0),
                    ("location_id.usage", "=", "internal"),
                    ("location_id.warehouse_id", "!=", False),
                ]
            )
            .lot_id.ids
        )

        def key(lot):
            before = [start - use.stop for use in free[lot.id] if use.stop <= start]
            after = [use.start - stop for use in free[lot.id] if use.start >= stop]
            hole = sum(
                min(gap, default=timedelta(days=9999)).total_seconds()
                for gap in (before, after)
            )
            return Gap(soon and lot.id not in shelf, hole, lot.name)

        return lots.sorted(key)
