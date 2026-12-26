# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models
from odoo.exceptions import UserError

from .sale_order_deposit import DEPOSIT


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

        def prepare(lines, kind, value, key):
            return super(AccountTax, self)._prepare_down_payment_lines(
                lines, company, kind, value, computation_key=key, **kwargs
            )

        computation_key = computation_key or "down_payment"
        deposits, rest = [], []
        for line in base_lines:
            record = line["record"]
            ours = getattr(record, "_name", "") == "sale.order.line"
            held = ours and record.pan_cost_kind in DEPOSIT
            (deposits if held else rest).append(line)
        if not deposits:
            return prepare(base_lines, amount_type, amount, computation_key)
        currency = deposits[0]["currency_id"]
        total = currency.round(
            sum(line["tax_details"]["total_included_currency"] for line in rest)
        )
        if amount_type == "percent":
            if currency.compare_amounts(total, 0) <= 0:
                raise UserError(
                    self.env._(
                        "There is only a deposit on this order: use a fixed amount."
                    )
                )
            return prepare(rest, amount_type, amount, computation_key)
        first = max(min(amount, total), 0.0)
        result = []
        if not currency.is_zero(first):
            result += prepare(rest, amount_type, first, computation_key)
        if currency.compare_amounts(amount, first) > 0:
            held = prepare(
                deposits, amount_type, amount - first, f"{computation_key},deposit"
            )
            account = company._pan_get_deposit_account()
            result += [{**line, "account_id": account} for line in held]
        return result
