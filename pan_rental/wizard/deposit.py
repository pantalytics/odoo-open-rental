# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class DepositWizard(models.TransientModel):
    _name = "pan.rental.deposit.wizard"
    _description = "Refund Deposit"

    order_id = fields.Many2one("sale.order", required=True, readonly=True)
    currency_id = fields.Many2one(related="order_id.currency_id", related_sudo=False)
    deposit = fields.Monetary(compute="_compute_amounts")
    costs = fields.Monetary(
        string="Late and Not Coming Back", compute="_compute_amounts"
    )
    keep = fields.Monetary(help="For damage, tax included.")
    reason = fields.Char()
    unpaid = fields.Monetary(
        compute="_compute_amounts", help="Still open on the invoices of this order."
    )
    refund = fields.Monetary(string="To Refund", compute="_compute_amounts")
    to_pay = fields.Monetary(compute="_compute_amounts")

    @api.model_create_multi
    def create(self, vals_list):
        dialogs = super().create(vals_list)
        dialogs.order_id.check_access("write")
        return dialogs

    @api.depends("order_id", "keep")
    def _compute_amounts(self):
        for wizard in self:
            order, currency = wizard.order_id, wizard.currency_id
            wizard.deposit = sum(
                currency.round(
                    line._pan_get_deposit_lines()[:1].tax_ids.compute_all(
                        price, currency, quantity
                    )["total_included"]
                )
                for line, (quantity, price) in order._pan_get_refunds().items()
            )
            wizard.costs = sum(
                currency.round(line.price_reduce_taxinc * line.qty_to_invoice)
                for line in order._pan_get_open_costs()
            )
            wizard.unpaid = max(
                sum(
                    move.currency_id._convert(
                        -move.amount_residual
                        if move.move_type == "out_refund"
                        else move.amount_residual,
                        currency,
                        order.company_id,
                        move.invoice_date,
                    )
                    for move in order.sudo().invoice_ids
                    if move.state == "posted"
                ),
                0.0,
            )
            rest = currency.round(
                wizard.deposit - wizard.costs - wizard.keep - wizard.unpaid
            )
            wizard.refund = max(rest, 0.0)
            wizard.to_pay = max(-rest, 0.0)

    def action_apply(self):
        self.ensure_one()
        order = self.order_id
        move = order._pan_refund_deposit(self.keep, self.reason)
        return order.action_view_invoice(invoices=move)
