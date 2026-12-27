# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.sale_management.controllers.portal import CustomerPortal
from odoo.exceptions import UserError
from odoo.http import request, route


class RentalPortal(CustomerPortal):
    @route()
    def portal_quote_option_update(self, order_id, line_id, *args, **kwargs):
        """A customer cannot choose more than are free. The answer says so, and the quotation stays as it was."""
        line = request.env["sale.order.line"].sudo().browse(int(line_id)).exists()
        if not line.pan_is_rental or line.order_id.id != order_id:
            return super().portal_quote_option_update(
                order_id, line_id, *args, **kwargs
            )
        before = line.product_uom_qty
        try:
            with request.env.cr.savepoint():
                result = super().portal_quote_option_update(
                    order_id, line_id, *args, **kwargs
                )
                request.env.flush_all()
                if line.product_uom_qty > before:
                    problem = line._pan_explain_quantity()
                    if problem:
                        raise UserError(problem)
        except UserError as error:
            request.env.invalidate_all()
            return {"pan_problem": str(error)}
        return result
