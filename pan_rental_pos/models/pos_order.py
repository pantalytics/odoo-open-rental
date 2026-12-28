# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class PosOrder(models.Model):
    _inherit = "pos.order"

    def action_pos_order_paid(self):
        """Whatever a till sends, before it is booked or delivered. A refund passes: what a till took before this
        module was there can still go back."""
        lines = self.lines.filtered(lambda line: not line.refunded_orderline_id)
        orders = lines.sale_order_origin_id | lines.sudo().sale_order_line_id.order_id
        orders._pan_refuse_till()
        return super().action_pos_order_paid()
