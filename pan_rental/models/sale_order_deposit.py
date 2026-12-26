# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models
from odoo.exceptions import UserError

# Lines about money that is held, or that comes out of it.
DEPOSIT = ("deposit", "deposit_back")
REFUND = ("deposit_back", "kept")
FIXED = {
    "product_id",
    "product_uom_qty",
    "product_uom_id",
    "price_unit",
    "discount",
    "tax_ids",
}


class SaleOrderLine(models.Model):
    """The deposit of a rented line: a line of its own, for the pieces of which the deposit is not refunded."""

    _inherit = "sale.order.line"

    def _pan_get_deposit_lines(self):
        return self.pan_cost_ids.filtered(lambda line: line.pan_cost_kind == "deposit")

    def _pan_get_refund_lines(self):
        return self.pan_cost_ids.filtered(
            lambda line: line.pan_cost_kind == "deposit_back"
        )

    def _pan_get_deposit_price(self):
        """Per piece, in the currency of the order. No pricelist and no discount: it is not a price."""
        self.ensure_one()
        product, order = self.product_id, self.order_id
        if not self.pan_is_rental or not product.pan_deposit:
            return 0.0
        return product.currency_id._convert(
            product.pan_deposit,
            order.currency_id,
            order.company_id,
            order.date_order or fields.Date.today(),
        )

    def _pan_get_deposit_name(self, deposit):
        """Under each other, as Odoo does with a product and its description."""
        self.ensure_one()
        products = (deposit | self.product_id).with_context(
            lang=self.order_id._get_lang(), display_default_code=False
        )
        return "\n".join(products.mapped("display_name"))

    def _pan_get_kept_pieces(self):
        """The customer still has them or gets them, in the unit of the product."""
        self.ensure_one()
        if self.state == "cancel" or not self.pan_is_rental:
            return 0.0
        return self.product_id.uom_id.round(
            self._pan_in_product_unit(self._pan_get_kept())
        )

    def _pan_make_deposit(self, refresh=False):
        """Adds the line for the deposit.

        :param refresh: also where there is a line already, or where somebody took it off
        """
        vals_list = []
        for line in self.exists():
            order = line.order_id
            deposits = line._pan_get_deposit_lines()
            if (
                (deposits and not refresh)
                or line.pan_cost_of_id
                or order.locked
                or order.state == "cancel"
            ):
                continue
            price = line._pan_get_deposit_price()
            # What is invoiced keeps its amount.
            if any(deposit._pan_is_invoiced() for deposit in deposits):
                continue
            if order.currency_id.is_zero(price):
                if order.state == "sale":
                    deposits.product_uom_qty = 0.0
                else:
                    deposits.unlink()
                continue
            product = order.company_id._pan_get_deposit_product()
            name = line._pan_get_deposit_name(product)
            if deposits:
                deposits.write({"price_unit": price, "name": name})
                continue
            vals_list.append(
                {
                    **order._pan_prepare_cost_line(
                        line, "deposit", name, price, line._pan_get_kept_pieces()
                    ),
                    "product_id": product.id,
                }
            )
        if vals_list:
            self.create(vals_list)
        self._pan_set_deposit()

    def _pan_set_deposit(self):
        """A deposit for what the customer has or gets, next to what was refunded. Never less than is invoiced: only
        Refund Deposit gives money back."""
        for line in self.exists():
            deposit = line._pan_get_deposit_lines()[:1]
            if not deposit or line.order_id.locked or line.state == "cancel":
                continue
            back = -sum(line._pan_get_refund_lines().mapped("qty_invoiced"))
            quantity = max(line._pan_get_kept_pieces() + back, deposit.qty_invoiced)
            if deposit.product_uom_id.compare(deposit.product_uom_qty, quantity):
                deposit.product_uom_qty = quantity

    def _pan_is_dead_deposit(self):
        """A refund whose credit note is gone, or a deposit for nothing."""
        self.ensure_one()
        if self.sudo().invoice_lines.filtered(
            lambda booked: booked.move_id.state != "cancel"
        ):
            return False
        return self.pan_cost_kind in REFUND or (
            self.pan_cost_kind == "deposit" and not self.product_uom_qty
        )

    def _pan_refuse_refund(self, vals):
        """What goes back is what Refund Deposit made of it."""
        if self.env.su:
            return
        if vals.get("pan_cost_kind") in REFUND or (
            FIXED & vals.keys()
            and any(
                line[name]
                != line._fields[name].convert_to_record(
                    line._fields[name].convert_to_cache(vals[name], line), line
                )
                for line in self
                if line.pan_cost_kind == "deposit_back"
                for name in FIXED & vals.keys()
            )
        ):
            raise UserError(self.env._("Use Refund Deposit."))

    def _pan_check_deposit_account(self):
        for line in self:
            if line.pan_cost_kind == "deposit" and line.price_unit:
                line.company_id._pan_get_deposit_account()

    def _pan_get_deposit_account(self):
        """What was held on an account goes off that same account."""
        self.ensure_one()
        if self.pan_cost_kind == "deposit_back":
            booked = (
                self.pan_cost_of_id._pan_get_deposit_lines()
                .sudo()
                .invoice_lines.filtered(lambda booked: booked.move_id.state == "posted")
            )
            if booked:
                return booked[-1].account_id
        return self.company_id._pan_get_deposit_account()

    def _compute_discount(self):
        ours = self.filtered(lambda line: line.pan_cost_kind in (*DEPOSIT, "kept"))
        super(SaleOrderLine, self - ours)._compute_discount()
        for line in ours:
            line.discount = line.discount

    def _compute_qty_to_invoice(self):
        """A cancelled order has nothing to invoice any more, and still a deposit to give back."""
        super()._compute_qty_to_invoice()
        for line in self:
            if line.pan_cost_kind in REFUND and line.state == "cancel":
                line.qty_to_invoice = line.product_uom_qty - line.qty_invoiced


class SaleOrder(models.Model):
    _inherit = "sale.order"

    pan_deposit_held = fields.Monetary(
        string="Deposit Held", compute="_compute_pan_deposit", compute_sudo=True
    )
    pan_deposit_refunded = fields.Monetary(
        string="Deposit Refunded", compute="_compute_pan_deposit", compute_sudo=True
    )

    def _compute_pan_deposit(self):
        """What the customer paid as a deposit and what went back, by the invoices that are posted."""
        for order in self:
            currency, held, back = order.currency_id, 0.0, 0.0
            lines = order.order_line.filtered(
                lambda line: line.pan_cost_kind in DEPOSIT
            ).invoice_lines.filtered(lambda line: line.parent_state == "posted")
            for move, booked in lines.grouped("move_id").items():
                amount = sum(booked.mapped("price_total"))
                if move.move_type == "out_refund" or amount < 0:
                    # Also on an invoice, when the costs are more than the deposit.
                    back += move.currency_id._convert(
                        abs(amount), currency, order.company_id, move.invoice_date
                    )
                else:
                    paid = max(amount - move.amount_residual, 0.0)
                    held += move.currency_id._convert(
                        paid, currency, order.company_id, move.invoice_date
                    )
            order.pan_deposit_held = currency.round(max(held - back, 0.0))
            order.pan_deposit_refunded = currency.round(back)

    def _pan_settle_deposit(self):
        """After a return, an undone one or a credit note that was thrown away."""
        for order in self:
            costs = order.order_line.filtered("pan_cost_of_id")
            refunds = costs.filtered(
                lambda line: (
                    line.pan_cost_kind in REFUND and line._pan_is_dead_deposit()
                )
            )
            refunds.sudo().unlink()
            for line in (costs - refunds).sudo():
                # Taken back with Odoo's own credit note.
                if line.pan_cost_kind in REFUND and not line.qty_invoiced:
                    line.product_uom_qty = 0.0
            order._pan_get_rental_lines()._pan_set_deposit()
