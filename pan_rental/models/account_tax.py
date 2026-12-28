# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models
from odoo.exceptions import UserError

from .sale_order_deposit import DEPOSIT_DOWN


class AccountTax(models.Model):
    _inherit = "account.tax"

    @api.model
    def _prepare_down_payment_lines(
        self, base_lines, company, amount_type, amount, computation_key="", **kwargs
    ):
        """A deposit is no turnover, so a down payment is of the rest. Odoo would book its share of the deposit as
        income, or under the tax of the rental.

        Only an amount that is more than the rest is worth takes from the deposit too, on the account for deposits.
        """

        def prepare(taken, kind, value, key):
            return super(AccountTax, self)._prepare_down_payment_lines(
                taken, company, kind, value, computation_key=key, **kwargs
            )

        computation_key = computation_key or "down_payment"
        deposits, rest, lines = [], [], self.env["sale.order.line"]
        for line in base_lines:
            record = line["record"]
            ours = record and getattr(record, "_name", "") == "sale.order.line"
            held = ours and record._pan_is_held()
            (deposits if held else rest).append(line)
            if ours and not held:
                lines |= record
        if not deposits:
            return prepare(base_lines, amount_type, amount, computation_key)
        currency = deposits[0]["currency_id"]

        def add_up(taken):
            details = [line["tax_details"] for line in taken]
            return currency.round(
                sum(
                    detail["total_excluded_currency"]
                    + detail["delta_total_excluded_currency"]
                    + sum(tax["tax_amount_currency"] for tax in detail["taxes_data"])
                    for detail in details
                )
            )

        if currency.is_zero(add_up(deposits)):
            return prepare(rest, amount_type, amount, computation_key)
        total = add_up(rest)
        if amount_type == "percent":
            if currency.compare_amounts(total, 0) <= 0:
                raise UserError(
                    self.env._(
                        "There is only a deposit on this order: use a fixed amount."
                    )
                )
            return prepare(rest, amount_type, amount, computation_key)
        # An earlier down payment took its part of the rest already.
        billed = sum(line._pan_get_billed() for line in lines)
        first = max(min(amount, currency.round(total - billed)), 0.0)
        result = []
        if not currency.is_zero(first):
            result += prepare(rest, amount_type, first, computation_key)
        if currency.compare_amounts(amount, first) > 0:
            key = f"{computation_key}{DEPOSIT_DOWN}"
            result += prepare(deposits, amount_type, amount - first, key)
        return result
