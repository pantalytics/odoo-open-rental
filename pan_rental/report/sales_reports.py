# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.tools import SQL


class SaleReport(models.Model):
    """A deposit is not a sale."""

    _inherit = "sale.report"

    def _where_sale(self):
        return f"""{super()._where_sale()}
            AND COALESCE(l.pan_cost_kind, '') NOT IN ('deposit', 'deposit_back')
            AND RIGHT(COALESCE(l.extra_tax_data->>'computation_key', ''), 8) != ',deposit'"""


class AccountInvoiceReport(models.Model):
    _inherit = "account.invoice.report"

    def _where(self):
        return SQL(
            """%s AND NOT EXISTS (
                SELECT 1 FROM res_company
                 WHERE res_company.pan_deposit_product_id = line.product_id
                    OR (line.is_downpayment AND res_company.pan_deposit_account_id = line.account_id)
            )""",
            super()._where(),
        )
