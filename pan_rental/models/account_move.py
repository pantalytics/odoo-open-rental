# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.exceptions import UserError

from .sale_order_deposit import DEPOSIT


class AccountMove(models.Model):
    _inherit = "account.move"

    def _post(self, soft=True):
        """What Odoo's own credit note took back is not held any more: the order asks for what is with the customer."""
        self._pan_check_refund()
        posted = super()._post(soft)
        credits = posted.filtered(lambda move: move.move_type == "out_refund")
        credits._pan_pay_open_invoices()
        credits.invoice_line_ids._pan_get_deposit_orders()._pan_settle_deposit()
        return posted

    def _pan_get_refund_booked(self):
        return self.sudo().invoice_line_ids.filtered(
            lambda line: "deposit_back" in line.sale_line_ids.mapped("pan_cost_kind")
        )

    def _pan_check_refund(self):
        """An amount that was changed here leaves a rest that nobody gives back."""
        for booked in self._pan_get_refund_booked():
            asked = booked.sale_line_ids
            if asked.product_uom_qty and booked.currency_id.compare_amounts(
                abs(booked.quantity * booked.price_unit * (1 - booked.discount / 100)),
                abs(asked.product_uom_qty * asked.price_unit),
            ):
                raise UserError(
                    self.env._(
                        "The deposit on %s was changed. Cancel it and use Refund Deposit: it asks what you keep.",
                        booked.move_id.display_name,
                    )
                )

    def _pan_pay_open_invoices(self):
        """A deposit that goes back while something is still to be paid goes off that first."""
        for move in self:
            orders = move._pan_get_refund_booked().sale_line_ids.order_id
            unpaid = orders.invoice_ids.filtered(
                lambda invoice, move=move: (
                    invoice.move_type == "out_invoice"
                    and invoice.state == "posted"
                    and invoice.currency_id == move.currency_id
                )
            )
            lines = (move.sudo() | unpaid).line_ids.filtered(
                lambda line: (
                    line.account_type == "asset_receivable" and not line.reconciled
                )
            )
            for same in lines.grouped(
                lambda line: (line.account_id, line.partner_id)
            ).values():
                if same.move_id & move and same.move_id - move:
                    same.reconcile()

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
