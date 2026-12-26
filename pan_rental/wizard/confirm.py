# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError

from ..models.sale_order_confirm import MANAGER


class RentalConfirm(models.TransientModel):
    _name = "pan.rental.confirm"
    _description = "Confirm Although Not Enough Is Free"

    order_id = fields.Many2one("sale.order", required=True, readonly=True)
    line_ids = fields.One2many("pan.rental.confirm.line", "confirm_id", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        dialogs = super().create(vals_list)
        dialogs.order_id.check_access("write")
        return dialogs

    def action_confirm(self):
        self.ensure_one()
        order = self.order_id
        if not self.env.user.has_group(MANAGER):
            raise AccessError(
                self.env._("Only a sales administrator confirms what is not free.")
            )
        # Nobody takes anything between looking again and confirming.
        self.env["pan.rental.guard"].sudo()._take(
            order._pan_get_rental_lines().product_id
        )
        self.env.invalidate_all()
        seen = {line.product_id: line.asked - line.free for line in self.line_ids}
        if any(
            product.uom_id.compare(need - free, seen.get(product, 0.0)) > 0
            for product, need, free in order._pan_get_shortages()[order]
        ):
            # Worse than what was said yes to.
            return order._pan_ask_short()
        order.with_context(
            pan_confirm_short=True, validate_analytic=True
        ).action_confirm()
        order._pan_log_short(self.line_ids)
        return {"type": "ir.actions.act_window_close"}


class RentalConfirmLine(models.TransientModel):
    _name = "pan.rental.confirm.line"
    _description = "Not Enough Free: Product"

    confirm_id = fields.Many2one(
        "pan.rental.confirm", required=True, ondelete="cascade"
    )
    product_id = fields.Many2one("product.product", required=True)
    asked = fields.Float(digits="Product Unit")
    free = fields.Float(digits="Product Unit")
    short = fields.Float(compute="_compute_short", digits="Product Unit")
    order_ids = fields.Many2many("sale.order", string="Promised To")

    @api.depends("asked", "free")
    def _compute_short(self):
        for line in self:
            line.short = line.asked - line.free
