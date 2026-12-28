# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    @api.model_create_multi
    def create(self, vals_list):
        transactions = super().create(vals_list)
        # Before the customer pays: is it still free? Kept for them while they pay.
        transactions.filtered(
            lambda tx: tx.operation != "refund"
        ).sale_order_ids._pan_hold()
        return transactions

    def _post_process(self):
        for tx in self:
            if tx.state == "pending":
                tx.sale_order_ids._pan_hold_pending()
            elif tx.state in ("cancel", "error"):
                for order in tx.sale_order_ids.filtered("pan_hold_until"):
                    # Another payment for it may be under way, or be done and waiting to be handled.
                    if not order.sudo().transaction_ids.filtered(
                        lambda other, tx=tx: (
                            other != tx
                            and other.operation != "refund"
                            and other.state not in ("cancel", "error")
                        )
                    ):
                        order.pan_hold_until = False
        return super()._post_process()

    def _check_amount_and_confirm_order(self):
        """What is paid and not free any more stays a quotation, with a to-do for the salesperson."""
        fits = self.filtered(
            lambda tx: all(
                order._pan_confirm_paid()
                for order in tx.sale_order_ids
                if order.pan_is_rental and order.state in ("draft", "sent")
            )
        )
        return super(PaymentTransaction, fits)._check_amount_and_confirm_order()
