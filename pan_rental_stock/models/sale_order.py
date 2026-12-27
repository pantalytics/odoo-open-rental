# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict
from datetime import timedelta

from odoo import fields, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _pan_get_warehouse(self):
        return self.warehouse_id

    # ------------------------------------------------------------------------------------- which piece for whom

    def _pan_get_lot_uses(self, products):
        """What the pieces of these products do in the period of this order: ``{product: (pieces, uses)}``."""
        self.ensure_one()
        warehouse = self._pan_get_warehouse()
        pieces = products._pan_get_pieces(self.company_id, warehouse)
        # Wide, to see the holes around the period too.
        around = timedelta(days=60)
        away = products._pan_get_away(
            self.pan_rental_start - around,
            self.pan_rental_stop + around,
            self.company_id,
            warehouse,
        )
        return {product: (pieces[product], away[product]) for product in products}

    def _pan_choose_pieces(self, chosen=None):
        """Gives every line as many serial numbers as it needs. What was chosen stays when it is free.

        :param chosen: ``{line: lots}`` that somebody asked for just now: refused when one is not free
        """
        result = super()._pan_choose_pieces()
        chosen = dict(chosen or {})
        for order in self:
            lines = order._pan_get_rental_lines().filtered("pan_has_lots")
            if not lines:
                continue
            start, stop = order.pan_rental_start, order.pan_rental_stop
            uses = order._pan_get_lot_uses(lines.product_id)
            for product, own in lines.grouped("product_id").items():
                pieces, away = uses[product]
                free = product._pan_get_free_lots(pieces, away, start, stop, order)
                left = product._pan_sort_lots(free, start, stop)
                # What the customer has. A piece that came back can go out again.
                taken = {
                    line: left.browse(line._pan_get_lots("return")) for line in own
                }
                back = {line: line._pan_get_lots_back() for line in own}
                left -= left.browse().union(*taken.values())
                for line in own:
                    asked = chosen.get(line, left.browse())
                    refused = asked - left - taken[line]
                    if refused:
                        order._pan_refuse_lot(refused[0], away, start, stop)
                    need = round(line._pan_get_waiting())
                    kept = asked | ((line.pan_lot_ids & left) - back[line])
                    kept -= taken[line]
                    if len(asked - taken[line]) > need:
                        raise UserError(
                            self.env._(
                                "%(product)s: %(count)s to choose.",
                                product=product.display_name,
                                count=need,
                            )
                        )
                    kept = kept[:need]
                    left -= kept
                    chosen[line] = kept
                # First everybody's own choice, then the rest.
                for line in own:
                    need = round(line._pan_get_waiting())
                    more = left[: max(need - len(chosen[line]), 0)]
                    left -= more
                    line._pan_set_lots(
                        taken[line]
                        | chosen[line]
                        | more
                        # Nothing to come: what it was stays visible.
                        | (left.browse() if need > 0 else back[line])
                    )
        return result

    def _pan_refuse_lot(self, lot, away, start, stop):
        for use in away:
            if (
                lot.id in use.lots
                and use.order != self
                and use.start < stop
                and use.stop > start
            ):
                raise UserError(
                    self.env._(
                        "%(lot)s is promised to somebody else in this period: %(order)s.",
                        lot=lot.name,
                        order=use.order.name or self.env._("a delivery"),
                    )
                )
        raise UserError(self.env._("%s is not free in this period.", lot.name))

    # ------------------------------------------------------------------------------------------ the goods move

    def _pan_hand_over(self, kind, items, date=None, charge_late=True):
        self._pan_lock_handover()
        items = [(line, quantity, dict(extra or {})) for line, quantity, extra in items]
        self._pan_set_warehouse(kind, items)
        self._pan_check_lots(kind, items)
        handovers = super()._pan_hand_over(kind, items, date, charge_late)
        for handover in handovers:
            if kind == "pickup":
                handover._pan_move_out()
            elif kind == "lost":
                handover._pan_move_lost()
                if handover.order_line_id.pan_has_lots:
                    self.env["sale.order.line"]._pan_let_go(
                        handover.lot_id, self.company_id
                    )
            else:
                handover._pan_move_back()
        if kind != "pickup":
            for line in handovers.order_line_id.filtered("pan_has_lots"):
                if line._pan_get_waiting() > 0:
                    line._pan_set_lots(line.pan_lot_ids - line._pan_get_lots_back())
        return handovers

    def _pan_set_warehouse(self, kind, items):
        """Picked up where the order is from; brought back there, or to another shop of the company."""
        guarded = self.env["product.product"]
        for line, __, extra in items:
            if kind == "lost":
                extra.pop("warehouse_id", None)
                guarded |= line.product_id.filtered("is_storable")
                continue
            asked = kind == "return" and extra.get("warehouse_id")
            warehouse = self.env["stock.warehouse"].sudo().browse(asked or ())
            if not asked:
                warehouse = self.warehouse_id.sudo()
            elif warehouse.company_id != self.company_id:
                raise UserError(self.env._("Choose a warehouse of this company."))
            extra["warehouse_id"] = warehouse.id
            if warehouse != self.warehouse_id and line.product_id.is_storable:
                guarded |= line.product_id
        # It does not come back to where somebody may be counting on it right now.
        self.env["pan.rental.guard"].sudo()._take(guarded)

    def _pan_check_lots(self, kind, items):
        Lot = self.env["stock.lot"]
        seen = defaultdict(float)
        for line, quantity, extra in items:
            lot = Lot.browse(extra.get("lot_id"))
            product = line.product_id
            if kind != "pickup":
                out = line._pan_get_lots_out()
                seen[line, lot] += quantity
                if lot and lot not in out and Lot not in out:
                    raise UserError(
                        self.env._("%(lot)s was not taken along.", lot=lot.name)
                    )
                if (
                    lot
                    and lot in out
                    and product.uom_id.compare(seen[line, lot], out[lot]) > 0
                ):
                    raise UserError(
                        self.env._("%(lot)s was not taken along.", lot=lot.name)
                    )
                if not lot and Lot not in out and out:
                    line._pan_check_lot(lot)
            if product.is_storable and product.tracking != "none":
                line._pan_check_lot(lot)
            if product.is_storable and product.tracking == "serial":
                if product.uom_id.compare(quantity, 1):
                    raise UserError(self.env._("%s is one piece.", lot.name))
        if kind == "pickup":
            self._pan_check_promised(items)

    def _pan_check_promised(self, items):
        """Another piece than the one chosen is fine, unless somebody else has to get it."""
        now = fields.Datetime.now()
        serials = [
            (line, self.env["stock.lot"].browse(extra["lot_id"]))
            for line, __, extra in items
            if line.pan_has_lots
        ]
        if not serials:
            return
        products = self.env["product.product"].union(
            *(line.product_id for line, __ in serials)
        )
        self.env["pan.rental.guard"].sudo()._take(products)
        uses = self._pan_get_lot_uses(products)
        start = min(self.pan_rental_start, now)
        stop = max(self.pan_rental_stop, now)
        for line in self.env["sale.order.line"].union(*(line for line, __ in serials)):
            lots = self.env["stock.lot"].union(
                *(lot for other, lot in serials if other == line)
            )
            pieces, away = uses[line.product_id]
            free = line.product_id._pan_get_free_lots(pieces, away, start, stop, self)
            for lot in lots:
                if lot.id in pieces.lots and lot.id not in free:
                    self._pan_refuse_lot(lot, away, start, stop)
            out = lots.browse(line._pan_get_lots("return"))
            back = line._pan_get_lots_back()
            rest = line.pan_lot_ids - out - lots - back
            need = round(line._pan_get_waiting()) - len(lots)
            line._pan_set_lots(
                out
                | lots
                | rest[: max(need, 0)]
                | (lots.browse() if need > 0 else back)
            )
