# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class SaleAdvancePaymentInv(models.TransientModel):
    _inherit = "sale.advance.payment.inv"

    def _prepare_down_payment_invoice_line_values(self, order, so_line, account):
        """What is held is on the account for deposits, also when down payments have an account of their own."""
        if so_line._pan_is_deposit_down():
            account = order.company_id._pan_get_deposit_account()
        return super()._prepare_down_payment_invoice_line_values(
            order, so_line, account
        )
