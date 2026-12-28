# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _pan_refuse_lot(self, lot, away, start, stop):
        repair = (
            lot.product_id._pan_get_repairs(self.company_id, self._pan_get_warehouse())
        ).filtered(lambda repair: repair.lot_id == lot.sudo())
        if repair:
            raise UserError(
                self.env._(
                    "%(lot)s is in repair: %(repair)s.",
                    lot=lot.name,
                    repair=repair[0].name,
                )
            )
        return super()._pan_refuse_lot(lot, away, start, stop)
