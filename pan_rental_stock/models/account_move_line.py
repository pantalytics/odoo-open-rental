# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _eligible_for_stock_account(self):
        """What is rented out is not sold: no cost of goods on the invoice."""
        if self.sudo().sale_line_ids.filtered("pan_is_rental"):
            return False
        return super()._eligible_for_stock_account()
