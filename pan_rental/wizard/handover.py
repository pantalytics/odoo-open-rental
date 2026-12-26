# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class HandoverWizard(models.TransientModel):
    _name = "pan.rental.handover.wizard"
    _description = "Pick Up or Return"

    # Nothing here is read as superuser: the dialog shows no more of an order than the order itself does.
    order_id = fields.Many2one("sale.order", required=True, readonly=True)
    company_id = fields.Many2one(related="order_id.company_id", related_sudo=False)
    partner_id = fields.Many2one(related="order_id.partner_id", related_sudo=False)
    currency_id = fields.Many2one(related="order_id.currency_id", related_sudo=False)
    kind = fields.Selection(
        [("pickup", "Pick-up"), ("return", "Return")], required=True, readonly=True
    )
    date = fields.Datetime(required=True, default=fields.Datetime.now)
    line_ids = fields.One2many(
        "pan.rental.handover.wizard.line",
        "wizard_id",
        compute="_compute_line_ids",
        compute_sudo=False,
        store=True,
        readonly=False,
    )
    has_lost = fields.Boolean(compute="_compute_has_lost")
    late_time = fields.Char(string="Late", compute="_compute_late")
    late_costs = fields.Monetary(compute="_compute_late")
    charge_late = fields.Boolean(string="Charge Late Costs", default=True)

    @api.model_create_multi
    def create(self, vals_list):
        dialogs = super().create(vals_list)
        dialogs.order_id.check_access("write")
        # Now, and not when somebody else saves something: the products are of who opened it too.
        dialogs._recompute_recordset(["line_ids"])
        return dialogs

    def write(self, vals):
        result = super().write(vals)
        if "order_id" in vals:
            self.order_id.check_access("write")
        return result

    @api.depends("order_id", "kind")
    def _compute_line_ids(self):
        """Everything there is to pick up or to return: the usual case is one click."""
        for wizard in self:
            commands = [Command.clear()]
            for line in wizard.order_id._pan_get_rental_lines():
                there = line._pan_get_open(wizard.kind)
                if there > 0:
                    commands += wizard._prepare_lines(line, there)
            wizard.line_ids = commands

    def _prepare_lines(self, line, there):
        return [
            Command.create(
                {"order_line_id": line.id, "there": there, "quantity": there}
            )
        ]

    @api.depends("line_ids.lost")
    def _compute_has_lost(self):
        for wizard in self:
            wizard.has_lost = any(line.lost > 0 for line in wizard.line_ids)

    @api.depends("date", "kind", "line_ids.quantity")
    def _compute_late(self):
        for wizard in self:
            order = wizard.order_id
            hours = (
                order._pan_get_late_hours(wizard.date)
                if wizard.kind == "return" and wizard.date
                else 0
            )
            wizard.late_time = order._pan_format_hours(hours) if hours else False
            wizard.late_costs = (
                sum(
                    order.currency_id.round(
                        order._pan_get_late_price(line.order_line_id, wizard.date)
                        * line._get_quantity()
                    )
                    for line in wizard.line_ids
                )
                if hours
                else 0.0
            )

    def _get_items(self):
        return [
            (line.order_line_id, line._get_quantity(), {})
            for line in self.line_ids
            if line._get_quantity()
        ]

    def action_apply(self):
        self.ensure_one()
        order = self.order_id
        order._pan_lock_handover()
        # A date nobody touched is now, not when the dialog was opened.
        date = min(self.date, fields.Datetime.now())
        if self.date > fields.Datetime.now():
            raise UserError(self.env._("The date is in the future."))
        for order_line, lines in self.line_ids.grouped("order_line_id").items():
            there = order_line._pan_get_open(self.kind)
            unit = order_line.product_id.uom_id
            if unit.compare(sum(lines.mapped("there")), there):
                raise UserError(
                    self.env._(
                        "Somebody else changed this order in the meantime. Close this and open it again."
                    )
                )
        items, lost = self._get_items(), self.line_ids.filtered("lost")
        if any(line.lost < 0 for line in lost) or (lost and self.kind != "return"):
            raise UserError(self.env._("Fill in how many."))
        if items or not lost:
            order._pan_hand_over(self.kind, items, date, self.charge_late)
        for line in lost:
            handovers = order._pan_hand_over("lost", [line._get_lost_item()], date)
            handovers.late_line_id = order._pan_charge_lost(
                line.order_line_id, line.lost, line.lost_price
            )
        return {"type": "ir.actions.act_window_close"}


class HandoverWizardLine(models.TransientModel):
    _name = "pan.rental.handover.wizard.line"
    _description = "Pick Up or Return: Product"

    wizard_id = fields.Many2one(
        "pan.rental.handover.wizard", required=True, ondelete="cascade"
    )
    order_line_id = fields.Many2one("sale.order.line", required=True)
    product_id = fields.Many2one(related="order_line_id.product_id", related_sudo=False)
    product_uom_id = fields.Many2one(
        related="order_line_id.product_id.uom_id", related_sudo=False
    )
    there = fields.Float(
        string="Open",
        digits="Product Unit",
        help="How many there were to pick up or to return when this was opened.",
    )
    quantity = fields.Float(string="Now", digits="Product Unit")
    lost = fields.Float(
        string="Not Coming Back",
        digits="Product Unit",
        help="Broken, stolen or sold: these do not come back.",
    )
    currency_id = fields.Many2one(related="wizard_id.currency_id", related_sudo=False)
    lost_price = fields.Monetary(
        string="Price",
        compute="_compute_lost_price",
        store=True,
        readonly=False,
        help="What the customer pays for each that does not come back. 0: nothing.",
    )

    @api.depends("order_line_id")
    def _compute_lost_price(self):
        for line in self:
            line.lost_price = line.wizard_id.order_id._pan_get_lost_price(
                line.product_id
            )

    @api.onchange("lost")
    def _onchange_lost(self):
        """What does not come back does not come back now either."""
        self.quantity = min(self.quantity, max(self.there - self.lost, 0.0))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.order_line_id.check_access("read")
        return lines

    def write(self, vals):
        result = super().write(vals)
        if "order_line_id" in vals:
            self.order_line_id.check_access("read")
        return result

    def _get_lost_item(self):
        self.ensure_one()
        return self.order_line_id, self.lost, {}

    def _get_quantity(self):
        self.ensure_one()
        return self.quantity
