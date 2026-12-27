# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class SaleOrder(models.Model):
    """Saving makes the line of a deposit. Until then the form says what it will be."""

    _inherit = "sale.order"

    pan_new_deposit = fields.Monetary(
        string="Deposit", compute="_compute_pan_new_deposit"
    )
    pan_total_deposit = fields.Monetary(
        string="Total with Deposit", compute="_compute_pan_new_deposit"
    )

    @api.depends(
        "state",
        "currency_id",
        "amount_total",
        "order_line.product_id",
        "order_line.product_uom_id",
        "order_line.product_uom_qty",
        "order_line.pan_is_rental",
    )
    def _compute_pan_new_deposit(self):
        for order in self:
            more = sum(
                line._pan_get_unsaved_deposit()
                for line in order.order_line
                if line.product_id and not line.pan_cost_of_id
            )
            deposits = order.order_line.filtered(
                lambda line: line.pan_cost_kind == "deposit"
            )
            # The deposit of a line that was taken off goes with it.
            lines = order.order_line._origin
            more -= sum(
                deposit.price_total
                for deposit in deposits
                if deposit.pan_cost_of_id._origin not in lines
            )
            has_more = not (order.currency_id or order.company_id.currency_id).is_zero(
                more
            )
            order.pan_new_deposit = has_more and more + sum(
                deposits.mapped("price_total")
            )
            order.pan_total_deposit = has_more and order.amount_total + more


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _pan_get_unsaved_deposit(self):
        """How much more or less the deposit of this line is once the order is saved, see ``_pan_make_deposit``."""
        self.ensure_one()
        order, saved = self.order_id, self._origin
        if self.id == saved.id or order.locked or order.state == "cancel":
            return 0.0
        is_other = (
            self.product_id._origin != saved.product_id
            or self.pan_is_rental != saved.pan_is_rental
        )
        if not is_other and (self.product_uom_qty, self.product_uom_id._origin) == (
            saved.product_uom_qty,
            saved.product_uom_id,
        ):
            return 0.0
        deposit = saved._pan_get_deposit_lines()[:1]
        if deposit and deposit not in order.order_line._origin:
            # Taken off on this same screen.
            return 0.0
        price = deposit.price_unit
        if is_other and not (deposit and deposit._pan_is_invoiced()):
            price = self._pan_get_deposit_price()
            if order.state == "sale" and not self._pan_has_pickup():
                price = 0.0
        quantity = (
            saved._pan_get_deposit_quantity(deposit)
            - saved._pan_get_kept_pieces()
            + self._pan_get_kept_pieces()
            if deposit
            else self._pan_get_kept_pieces()
        )
        product = order.company_id.sudo().pan_deposit_product_id
        taxes = (
            deposit.tax_ids
            if deposit
            else order.fiscal_position_id.map_tax(
                product.taxes_id._filter_taxes_by_company(order.company_id)
            )
        )
        amounts = taxes.compute_all(
            price,
            currency=order.currency_id,
            quantity=quantity,
            product=product,
            partner=order.partner_shipping_id,
        )
        return amounts["total_included"] - deposit.price_total
