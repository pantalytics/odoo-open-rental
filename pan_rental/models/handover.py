# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models
from odoo.exceptions import UserError


class RentalHandover(models.Model):
    """Pieces that went out or came back. Written once; a mistake is undone, which stays visible."""

    _name = "pan.rental.handover"
    _description = "Pick-up or Return"
    _order = "date desc, id desc"
    _rec_name = "order_id"

    order_line_id = fields.Many2one(
        "sale.order.line",
        string="Order Line",
        required=True,
        readonly=True,
        index=True,
        ondelete="cascade",
    )
    order_id = fields.Many2one(
        related="order_line_id.order_id", store=True, index=True, precompute=True
    )
    company_id = fields.Many2one(
        related="order_line_id.company_id", store=True, precompute=True
    )
    partner_id = fields.Many2one(related="order_id.partner_id", string="Customer")
    product_id = fields.Many2one(
        related="order_line_id.product_id", store=True, precompute=True
    )
    kind = fields.Selection(
        [("pickup", "Pick-up"), ("return", "Return"), ("lost", "Not Coming Back")],
        required=True,
        readonly=True,
    )
    date = fields.Datetime(required=True, readonly=True)
    quantity = fields.Float(digits="Product Unit", required=True, readonly=True)
    product_uom_id = fields.Many2one(related="product_id.uom_id")
    user_id = fields.Many2one(
        "res.users",
        string="By",
        readonly=True,
        default=lambda self: self.env.user,
    )
    undone = fields.Boolean(readonly=True)
    undone_by_id = fields.Many2one("res.users", string="Undone By", readonly=True)
    undone_date = fields.Datetime(readonly=True)
    late_line_id = fields.Many2one(
        "sale.order.line", string="Costs", readonly=True, ondelete="set null"
    )

    _check_quantity = models.Constraint(
        "CHECK(quantity > 0)", "A pick-up or return is of at least one piece."
    )

    def action_undo(self):
        """As if it did not happen. Asked for by a button on the line."""
        short = self.env["sale.order"]
        for handover in self:
            handover.order_id.check_access("write")
            handover.order_id._pan_lock_handover()
            if handover.undone:
                raise UserError(self.env._("This was undone already."))
            line = handover.order_line_id
            if (
                handover.kind == "pickup"
                and line.product_id.uom_id.compare(
                    handover._pan_get_still_out(), handover.quantity
                )
                < 0
            ):
                raise UserError(
                    self.env._(
                        "%s came back already: undo the return first.",
                        line.product_id.display_name,
                    )
                )
            handover._pan_undo()
            handover.order_id._pan_log_handover(handover, undone=True)
            line._pan_settle_price()
            handover.order_id._pan_settle_deposit()
            # What was free again may be promised to somebody else by now. It did happen: this order is short then.
            handover.order_id._pan_take(refuse=False)
            if handover.kind == "return":
                short |= handover.order_id._pan_get_short_others(line.product_id)
        if not short:
            return True
        names = ", ".join(short.mapped("name"))
        for order in self.order_id:
            order.message_post(body=self.env._("Short because of this: %s", names))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "warning",
                "message": self.env._("Not enough free any more for %s.", names),
                "sticky": True,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def _pan_get_still_out(self):
        """How many of what was handed over here the customer has, in the unit of the product."""
        self.ensure_one()
        return self.order_line_id._pan_get_out()

    def _pan_take_off(self, sign=1):
        """There are fewer of them from now on; ``-1``: they are there after all."""
        self.product_id._pan_take_off(sign * self.quantity, self.company_id)

    def _pan_undo(self):
        self.ensure_one()
        late = self.late_line_id
        if late:
            # Invoiced already: Odoo then asks for a credit note.
            late.product_uom_qty = max(late.product_uom_qty - self.quantity, 0.0)
            if not late.product_uom_qty and not late.invoice_lines:
                late.unlink()
        if self.kind == "lost":
            self._pan_take_off(-1)
        self.sudo().write(
            {
                "undone": True,
                "undone_by_id": self.env.uid,
                "undone_date": fields.Datetime.now(),
            }
        )
