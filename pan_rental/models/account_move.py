# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models

from .sale_order_deposit import DEPOSIT


class AccountMove(models.Model):
    _inherit = "account.move"

    def button_cancel(self):
        orders = self.invoice_line_ids._pan_get_deposit_orders()
        result = super().button_cancel()
        orders._pan_settle_deposit()
        return result


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def unlink(self):
        """A credit note that is thrown away gave nothing back: the deposit can be refunded again."""
        orders = self._pan_get_deposit_orders()
        result = super().unlink()
        orders._pan_settle_deposit()
        return result

    def _pan_get_deposit_orders(self):
        return (
            self.sudo()
            .sale_line_ids.filtered(
                lambda line: line.pan_cost_kind in (*DEPOSIT, "kept")
            )
            .order_id
        )
