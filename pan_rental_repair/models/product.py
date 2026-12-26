# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models
from odoo.addons.pan_rental.models.product_product import LATE_AWAY
from odoo.addons.pan_rental.tools import Use


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _pan_get_repairs(self, company, warehouse=False):
        """Repairs of our own pieces that are agreed or going on. Of a customer's thing we have no piece in stock."""
        serials = self.filtered(
            lambda product: product.is_storable and product.tracking == "serial"
        )
        repairs = (
            self.env["repair.order"]
            .sudo()
            .search(
                [
                    ("product_id", "in", serials.ids),
                    ("company_id", "=", company.id),
                    ("state", "in", ("confirmed", "under_repair")),
                    ("lot_id", "!=", False),
                ]
            )
        )
        if not repairs:
            return repairs
        pieces = repairs.product_id.with_env(self.env)._pan_get_pieces(
            company, warehouse
        )
        return repairs.filtered(
            lambda repair: (
                repair.lot_id.id in pieces[repair.product_id.with_env(self.env)].lots
            )
        )

    def _pan_get_away(self, start, stop, company, warehouse=False):
        """Nobody knows when a repair is done, so it is away for a day more, as what is late."""
        away = super()._pan_get_away(start, stop, company, warehouse)
        now = fields.Datetime.now()
        for repair in self._pan_get_repairs(company, warehouse):
            begin = repair.schedule_date
            if repair.state == "under_repair":
                begin = min(begin, now)
            until = max(begin, now) + LATE_AWAY
            if begin < stop and until > start:
                away[repair.product_id.with_env(self.env)].append(
                    Use(begin, until, 1.0, self.env["sale.order"], (repair.lot_id.id,))
                )
        return away

    def _pan_get_overbooked(self, company, warehouse=False):
        result = super()._pan_get_overbooked(company, warehouse)
        repairs = self._pan_get_repairs(company, warehouse)
        return result | repairs.product_id.with_env(self.env)
