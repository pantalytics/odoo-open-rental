# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import SQL


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _pan_sum_invoiced(self, posted=False):
        """Quantity and amount on invoices, less what is on credit notes, in the unit and currency of the order.

        :param posted: leave out what is still a draft
        """
        quantity, amount = 0.0, 0.0
        for line in self.sudo():
            for booked in line.invoice_lines:
                move = booked.move_id
                if move.state == "cancel" or (posted and move.state != "posted"):
                    continue
                sign = -1 if move.move_type == "out_refund" else 1
                quantity += sign * booked.product_uom_id._compute_quantity(
                    booked.quantity, line.product_uom_id, round=False
                )
                # As the price has it: with tax or without.
                amount += sign * move.currency_id._convert(
                    move.currency_id.round(
                        booked.quantity
                        * booked.price_unit
                        * (1 - booked.discount / 100)
                    ),
                    line.currency_id,
                    line.company_id,
                    move.invoice_date or fields.Date.today(),
                )
        return quantity, amount

    def _pan_get_refundable(self):
        """How many pieces of a rented line have a deposit to give back, and the amount for each.

        Both by what is really on the invoices, so that nothing goes back twice and the last one takes what is left.
        """
        self.ensure_one()
        got, paid = self._pan_get_deposit_lines()._pan_sum_invoiced(posted=True)
        back, repaid = self._pan_get_refund_lines()._pan_sum_invoiced()
        unit = self.product_id.uom_id
        held = unit.round(got + back)
        amount = self.currency_id.round(paid + repaid)
        quantity = min(unit.round(held - self._pan_get_kept_pieces()), held)
        if (
            unit.compare(quantity, 0) <= 0
            or self.currency_id.compare_amounts(amount, 0) <= 0
        ):
            return 0.0, 0.0
        return quantity, amount / held


class SaleOrder(models.Model):
    """Giving a deposit back."""

    _inherit = "sale.order"

    pan_has_refund = fields.Boolean(
        string="Deposit to Refund",
        compute="_compute_pan_has_refund",
        search="_search_pan_has_refund",
        compute_sudo=True,
    )

    def _compute_pan_has_refund(self):
        for order in self:
            order.pan_has_refund = bool(order._pan_get_refunds())

    @api.model
    def _search_pan_has_refund(self, operator, value):
        if operator != "in":
            return NotImplemented
        # Everything there can be, also with an invoice that is still a draft; the order itself knows.
        self.env["sale.order.line"].flush_model()
        self.env["sale.order"].flush_model(["state"])
        rows = self.env.execute_query(
            SQL(
                """
                SELECT DISTINCT rented.order_id
                  FROM sale_order_line rented
                  JOIN sale_order o ON o.id = rented.order_id
                  JOIN product_product product ON product.id = rented.product_id
                  JOIN product_template template ON template.id = product.product_tmpl_id
                  JOIN (
                        SELECT pan_cost_of_id, SUM(qty_invoiced) AS held
                          FROM sale_order_line
                         WHERE pan_cost_kind IN ('deposit', 'deposit_back')
                      GROUP BY pan_cost_of_id
                        HAVING SUM(qty_invoiced) > 0
                       ) deposit ON deposit.pan_cost_of_id = rented.id
                 WHERE o.state = 'cancel'
                    OR rented.product_uom_id != template.uom_id
                    OR deposit.held > rented.product_uom_qty
                       - COALESCE(rented.pan_qty_returned, 0) - COALESCE(rented.pan_qty_lost, 0)
                """
            )
        )
        orders = self.sudo().browse(order_id for (order_id,) in rows)
        return Domain("id", "in", orders.filtered("pan_has_refund").ids)

    def _pan_get_refunds(self):
        """``{rented line: (pieces, amount for each)}`` of the deposit that can go back now."""
        self.ensure_one()
        refunds = {}
        for line in self._pan_get_rental_lines():
            quantity, price = line._pan_get_refundable()
            if quantity:
                refunds[line] = quantity, price
        return refunds

    def _pan_get_open_costs(self):
        """Late or not coming back, and not invoiced yet: the customer pays it out of the deposit."""
        return self.order_line.filtered(
            lambda line: (
                line.pan_cost_kind in ("late", "longer", "lost")
                and line.product_uom_id.compare(line.qty_to_invoice, 0) > 0
            )
        )

    def action_pan_refund_deposit(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Refund Deposit"),
            "res_model": "pan.rental.deposit.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_order_id": self.id},
        }

    def _pan_refund_deposit(self, keep=0.0, reason=False):
        """A draft credit note for the deposit of what is back or does not come, less what the customer has to pay.

        :param keep: what we keep for damage, tax included
        """
        self.ensure_one()
        self._pan_lock_handover()
        refunds = self._pan_get_refunds()
        if not refunds:
            raise UserError(self.env._("%s has no deposit to refund.", self.name))
        lang = self._get_lang()
        customer = self.with_context(lang=lang)
        vals_list, total = [], 0.0
        for line, (quantity, price) in refunds.items():
            deposit = line._pan_get_deposit_lines()[:1]
            name = customer.env._(
                "Deposit refund: %s",
                line.product_id.with_context(
                    lang=lang, display_default_code=False
                ).display_name,
            )
            vals = self._pan_prepare_cost_line(
                line, "deposit_back", name, price, -quantity
            )
            vals.update(
                product_id=deposit.product_id.id,
                product_uom_id=deposit.product_uom_id.id,
                tax_ids=[(6, 0, deposit.tax_ids.ids)],
            )
            vals_list.append(vals)
        lines = self.env["sale.order.line"].sudo().create(vals_list)
        total = -sum(lines.mapped("price_total"))
        if keep < 0 or self.currency_id.compare_amounts(keep, total) > 0:
            raise UserError(self.env._("You can keep the deposit, and not more."))
        if not self.currency_id.is_zero(keep):
            lines |= self._pan_keep_deposit(next(iter(refunds)), keep, reason)
        lines |= self._pan_get_open_costs()
        self._pan_get_rental_lines().sudo()._pan_set_deposit()
        # Read access to invoices is not of everybody who may change the order.
        move = (
            self.sudo()
            .with_context(pan_invoice_only=lines.ids)
            ._create_invoices(final=True)
        )
        booked = (
            self._pan_get_rental_lines()
            ._pan_get_deposit_lines()
            .sudo()
            .invoice_lines.move_id.filtered(
                lambda m: m.move_type == "out_invoice" and m.state == "posted"
            )
        )
        credit = move.sudo()
        if credit.move_type == "out_refund" and len(booked) == 1:
            # An unpaid invoice is then paid with it, and the reader finds the one with the other.
            credit.reversed_entry_id = booked
        return move

    def _pan_keep_deposit(self, line, amount, reason):
        lang = self._get_lang()
        name = reason or self.with_context(lang=lang).env._("Damage")
        vals = self._pan_prepare_cost_line(line, "kept", name, 0.0, 1)
        cost = self.env["sale.order.line"].sudo().create([vals])
        # The amount is what the customer pays, so with the tax.
        if not all(cost.tax_ids.mapped("price_include")):
            amount = cost.tax_ids._get_tax_details(
                amount,
                1.0,
                rounding_method="round_globally",
                special_mode="total_included",
            )["total_excluded"]
        cost.price_unit = amount
        return cost

    def _get_invoiceable_lines(self, final=False):
        lines = super()._get_invoiceable_lines(final=final)
        only = self.env.context.get("pan_invoice_only")
        return lines if only is None else lines.filtered(lambda line: line.id in only)
