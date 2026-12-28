# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from markupsafe import Markup

from odoo import models
from odoo.exceptions import RedirectWarning, UserError

MANAGER = "sales_team.group_sale_manager"


class SaleOrder(models.Model):
    """Confirming what is not free: refused, unless an administrator says so."""

    _inherit = "sale.order"

    def action_confirm(self):
        # The context of the Confirm button. Code that confirms, as a payment does, gets a refusal.
        if len(self) == 1 and self.env.context.get("validate_analytic"):
            action = self._pan_ask_short()
            if action:
                return action
        return super().action_confirm()

    def _pan_ask_short(self):
        """The question whether to confirm although not enough is free, for who may, or nothing."""
        self.ensure_one()
        if (
            not self.pan_is_rental
            or self.state not in ("draft", "sent")
            or self.env.context.get("pan_confirm_short")
            or self.env.su
            or not self.env.user.has_group(MANAGER)
        ):
            return None
        short = self._pan_get_shortages()[self]
        if not short:
            return None
        self._pan_check_lines()
        dialog = self.env["pan.rental.confirm"].create(
            {
                "order_id": self.id,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "asked": need,
                            "free": free,
                            "order_ids": [(6, 0, self._pan_get_others(product).ids)],
                        },
                    )
                    for product, need, free in short
                ],
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Not Enough Free"),
            "res_model": "pan.rental.confirm",
            "res_id": dialog.id,
            "view_mode": "form",
            "target": "new",
        }

    def _pan_may_be_short(self):
        # The context alone is not enough: anybody can send one.
        return super()._pan_may_be_short() or bool(
            self.env.context.get("pan_confirm_short")
            and not self.env.su
            and self.env.user.has_group(MANAGER)
        )

    def _pan_log_short(self, lines):
        """Who confirmed what was not there. The author of the message is who did it."""
        rows = Markup().join(
            Markup("<li>%s %s</li>")
            % (
                self._pan_format_shortage(line.product_id, line.asked, line.free),
                ", ".join(line.order_ids.mapped("name")),
            )
            for line in lines
        )
        self.message_post(
            body=Markup("%s<ul>%s</ul>")
            % (self.env._("Confirmed although not enough is free."), rows)
        )

    # ------------------------------------------------------------------------------------- paid or signed online

    def _pan_confirm_paid(self, signed=False):
        """Whether this order can be confirmed; otherwise the salesperson gets a to-do and the customer no error."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                self._pan_check_confirm()
        except (RedirectWarning, UserError) as error:
            if self._pan_get_shortages()[self]:
                summary = (
                    self.env._("Signed, but not free any more")
                    if signed
                    else self.env._("Paid, but not free any more")
                )
            else:
                summary = (
                    self.env._("Signed, but not confirmed")
                    if signed
                    else self.env._("Paid, but not confirmed")
                )
            self.activity_schedule(
                "mail.mail_activity_data_todo",
                summary=summary,
                note=error.args[0],
                user_id=self.user_id.id or self.team_id.user_id.id or self.env.uid,
            )
            return False
        return True

    def _pan_check_confirm(self):
        self._pan_take()
        self._pan_check_lines()
        self.order_line._pan_check_deposit_account()

    def _validate_order(self):
        """What a customer signs and cannot be confirmed stays a quotation: the signature is there, and somebody has
        to call."""
        orders = self
        if self.env.context.get("sale_include_signature"):
            orders = self.filtered(
                lambda order: (
                    not order.pan_is_rental
                    or order.state not in ("draft", "sent")
                    or order._pan_confirm_paid(signed=True)
                )
            )
        if orders:
            return super(SaleOrder, orders)._validate_order()
        return None
