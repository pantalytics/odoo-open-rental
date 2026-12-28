# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import RedirectWarning, UserError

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
# How the tax key of a down payment on a deposit ends.
DEPOSIT_DOWN = ",deposit"
LINK = {"pan_cost_kind", "pan_cost_of_id"}


class SaleOrderLine(models.Model):
    """The deposit of a rented line: a line of its own, for the pieces of which the deposit is not refunded."""

    _inherit = "sale.order.line"

    def _pan_get_deposit_lines(self):
        return self.pan_cost_ids.filtered(lambda line: line.pan_cost_kind == "deposit")

    def _pan_get_refund_lines(self):
        return self.pan_cost_ids.filtered(
            lambda line: line.pan_cost_kind == "deposit_back"
        )

    def _pan_is_deposit_down(self):
        """The part of a down payment that is held."""
        self.ensure_one()
        key = (self.extra_tax_data or {}).get("computation_key") or ""
        return self.is_downpayment and key.endswith(DEPOSIT_DOWN)

    def _can_be_edited_on_portal(self):
        """The deposit follows the pieces a customer chooses, and so do the other costs."""
        return super()._can_be_edited_on_portal() and not self.pan_cost_of_id

    def _pan_is_held(self):
        self.ensure_one()
        return self.pan_cost_kind in DEPOSIT or self._pan_is_deposit_down()

    def _pan_get_deposit_key(self):
        """Taxes are rounded per key. Without one of its own a deposit gets the cent that is over on the rental, and
        that cent stays on the account."""
        self.ensure_one()
        return f"pan_deposit,{self.id}"

    def _prepare_base_line_for_taxes_computation(self, **kwargs):
        if self.pan_cost_kind in DEPOSIT:
            kwargs = {"computation_key": self._pan_get_deposit_key(), **kwargs}
        return super()._prepare_base_line_for_taxes_computation(**kwargs)

    def _pan_get_billed(self):
        """The amount on invoices with tax, less credit notes, drafts included, in the currency of the order."""
        self.ensure_one()
        billed = 0.0
        for booked in self.sudo().invoice_lines:
            move = booked.move_id
            if move.state != "cancel":
                billed += move.currency_id._convert(
                    -move.direction_sign * booked.price_total,
                    self.currency_id,
                    self.company_id,
                    move.invoice_date or fields.Date.today(),
                )
        return billed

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
                # Nobody returns it, so nobody would give the deposit back.
                or (order.state == "sale" and not line._pan_has_pickup())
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
            quantity = line._pan_get_deposit_quantity(deposit)
            if deposit.product_uom_id.compare(deposit.product_uom_qty, quantity):
                deposit.product_uom_qty = quantity

    def _pan_get_deposit_quantity(self, deposit):
        self.ensure_one()
        back = -sum(self._pan_get_refund_lines().mapped("qty_invoiced"))
        return max(self._pan_get_kept_pieces() + back, deposit.qty_invoiced)

    def _pan_is_free_to_go(self):
        """On no invoice or credit note."""
        self.ensure_one()
        return not self.sudo().invoice_lines.filtered(
            lambda booked: booked.move_id.state != "cancel"
        )

    def _pan_is_dead_deposit(self):
        """A refund whose credit note is gone, or a deposit for nothing."""
        self.ensure_one()
        return (
            self._pan_is_free_to_go()
            and self.pan_cost_kind in REFUND
            or (self.pan_cost_kind == "deposit" and not self.product_uom_qty)
        )

    def _pan_refuse_refund(self, vals):
        """What goes back is what Refund Deposit made of it, and what a line is does not change."""
        if self.env.su:
            return
        if any(
            line._pan_differs(vals, FIXED)
            if line.pan_cost_kind == "deposit_back"
            else vals.get("pan_cost_kind") in REFUND
            and line._pan_differs(vals, {"pan_cost_kind"})
            for line in self
        ):
            raise UserError(self.env._("Use Refund Deposit."))
        if any(
            line._pan_differs(vals, LINK)
            or (
                (line.pan_cost_of_id or line.pan_cost_ids)
                and line._pan_differs(vals, {"order_id"})
            )
            for line in self
        ):
            raise UserError(
                self.env._("The costs and the deposit of a rental stay with it.")
            )

    def _pan_differs(self, vals, names):
        self.ensure_one()
        return any(
            self[name]
            != self._fields[name].convert_to_record(
                self._fields[name].convert_to_cache(vals[name], self), self
            )
            for name in names & vals.keys()
        )

    @api.ondelete(at_uninstall=False)
    def _unlink_except_deposit(self):
        """Without its line nobody knows any more that a deposit is held, or that it went back already."""
        for line in self.pan_cost_of_id | self.filtered("pan_cost_ids"):
            booked = line.pan_cost_ids.filtered(
                lambda cost: (
                    cost.pan_cost_kind in (*DEPOSIT, "kept")
                    and not cost._pan_is_free_to_go()
                )
            )
            if booked & self and (
                line not in self
                or line.product_uom_id.compare(line._pan_count_held(), 0)
            ):
                raise UserError(
                    self.env._(
                        "%s: its deposit is on an invoice. Refund the deposit or credit the invoice first.",
                        line.product_id.display_name,
                    )
                )

    def _pan_count_held(self):
        """Of how many pieces the deposit is on an invoice and not back, drafts included."""
        self.ensure_one()
        lines = self._pan_get_deposit_lines() | self._pan_get_refund_lines()
        return sum(lines.mapped("qty_invoiced"))

    def _pan_check_deposit_account(self):
        for line in self:
            if line.pan_cost_kind == "deposit" and line.price_unit:
                company = line.company_id
                if company._pan_get_deposit_account(check=False):
                    continue
                text = company._pan_format_no_deposit_account()
                if self.env.user.has_group("base.group_system"):
                    raise RedirectWarning(
                        text,
                        self.env.ref("pan_rental.settings_action").id,
                        self.env._("Settings"),
                    )
                raise UserError(text)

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

    def _pan_misses_deposit_account(self):
        """There is a deposit, or there will be one once the order is saved, and nowhere to book it."""
        self.ensure_one()
        return bool(
            self.pan_new_deposit
            or any(
                line.pan_cost_kind == "deposit" and line.price_unit
                for line in self.order_line
            )
        ) and not self.company_id._pan_get_deposit_account(check=False)

    def _compute_pan_deposit(self):
        """What the customer paid as a deposit and what went back, by the invoices that are posted."""
        for order in self:
            currency, held, back = order.currency_id, 0.0, 0.0
            lines = order.order_line.filtered(
                lambda line: line._pan_is_held()
            ).invoice_lines.filtered(lambda line: line.parent_state == "posted")
            for move, booked in lines.grouped("move_id").items():
                sign = -1 if move.move_type == "out_refund" else 1
                amounts = {
                    line: move.currency_id._convert(
                        sign * line.price_total,
                        currency,
                        order.company_id,
                        move.invoice_date,
                    )
                    for line in booked
                }
                charged = sum(amount for amount in amounts.values() if amount > 0)
                if charged and sign > 0:
                    # A last invoice that became a credit note is for what was paid before.
                    charged -= move.currency_id._convert(
                        move._pan_get_unpaid(),
                        currency,
                        order.company_id,
                        move.invoice_date,
                    )
                held += max(charged, 0.0)
                held += sum(amount for amount in amounts.values() if amount < 0)
                # Not what Odoo's own credit note took back with the whole invoice.
                back -= sum(
                    amount
                    for line, amount in amounts.items()
                    if "deposit_back" in line.sale_line_ids.mapped("pan_cost_kind")
                )
            order.pan_deposit_held = currency.round(max(held, 0.0))
            order.pan_deposit_refunded = currency.round(max(back, 0.0))

    def _get_prepayment_required_amount(self):
        """A part to pay online is of the rental, as a down payment in percent is. All is all."""
        amount = super()._get_prepayment_required_amount()
        deposits = self.order_line.filtered(lambda line: line.pan_cost_kind in DEPOSIT)
        if not amount or not deposits or self.prepayment_percent >= 1:
            return amount
        rest = self.amount_total - sum(deposits.mapped("price_total"))
        if self.currency_id.compare_amounts(rest, 0) <= 0:
            return amount
        return self.currency_id.round(rest * self.prepayment_percent)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_deposit(self):
        for order in self:
            if any(
                line.product_uom_id.compare(line._pan_count_held(), 0) > 0
                for line in order._pan_get_rental_lines()
            ) or any(
                line._pan_is_deposit_down() and line.qty_invoiced
                for line in order.order_line
            ):
                raise UserError(
                    self.env._(
                        "%s has a deposit on an invoice. Refund it first.",
                        order.name,
                    )
                )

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
