# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.fields import Command


class HandoverWizard(models.TransientModel):
    _inherit = "pan.rental.handover.wizard"

    has_lots = fields.Boolean(compute="_compute_has_lots")
    only_serials = fields.Boolean(compute="_compute_has_lots")
    lot_ids = fields.Many2many("stock.lot", compute="_compute_lot_ids")

    @api.depends("line_ids.lot_id")
    def _compute_lot_ids(self):
        for wizard in self:
            wizard.lot_ids = wizard.line_ids.lot_id

    @api.depends("line_ids.has_lots", "line_ids.is_serial")
    def _compute_has_lots(self):
        for wizard in self:
            wizard.has_lots = any(wizard.line_ids.mapped("has_lots"))
            wizard.only_serials = all(wizard.line_ids.mapped("is_serial"))

    def _prepare_lines(self, line, there):
        """A row for every serial number or batch."""
        if self.kind == "return":
            rows = sorted(
                line._pan_get_lots_out().items(), key=lambda row: row[0].name or ""
            )
        elif line.product_id.is_storable and line.product_id.tracking != "none":
            rows = self._get_rows(line, there)
        else:
            return super()._prepare_lines(line, there)
        return [
            Command.create(
                {
                    "order_line_id": line.id,
                    "there": quantity,
                    "quantity": quantity,
                    "lot_id": lot.id,
                }
            )
            for lot, quantity in rows
        ]

    def _get_rows(self, line, there):
        Lot = self.env["stock.lot"]
        unit = line.product_id.uom_id
        left = there
        rows = []
        if line.product_id.tracking == "serial":
            chosen = self._get_serials(line, round(left))
            for index in range(round(left)):
                rows.append((chosen[index : index + 1], 1.0))
        else:
            for quant in (
                self.env["stock.quant"]
                .sudo()
                ._gather(line.product_id, self.order_id.warehouse_id.lot_stock_id)
            ):
                part = min(left, quant.quantity)
                if unit.compare(part, 0) > 0 and quant.lot_id:
                    if rows and rows[-1][0] == quant.lot_id:
                        rows[-1] = quant.lot_id, rows[-1][1] + part
                    else:
                        rows.append((quant.lot_id, part))
                    left -= part
            if unit.compare(left, 0) > 0:
                rows.append((Lot, left))
        return rows

    def _get_serials(self, line, count):
        """What was chosen when it is there, and the best of the others for the rest."""
        found = line._pan_get_pickup_lots()
        own = found & line.pan_lot_ids
        lines = self.order_id._pan_get_rental_lines()
        # A line that is done keeps the numbers it had, and does not need them any more.
        others = lines.filtered(
            lambda other: (
                other.product_id == line.product_id and other._pan_get_waiting() > 0
            )
        )
        rest = found - own - (others - line).pan_lot_ids
        # Lines of one product that both miss one do not get the same.
        for other in others:
            if other == line:
                break
            missing = round(other._pan_get_waiting()) - len(found & other.pan_lot_ids)
            rest = rest[max(missing, 0) :]
        return own[:count].sorted("name") + rest[: max(count - len(own), 0)]

    def _get_items(self):
        return [
            (line, quantity, {**extra, "lot_id": row.lot_id.id})
            for row, (line, quantity, extra) in zip(
                self.line_ids.filtered(lambda row: row._get_quantity()),
                super()._get_items(),
                strict=True,
            )
        ]


class HandoverWizardLine(models.TransientModel):
    _inherit = "pan.rental.handover.wizard.line"

    lot_id = fields.Many2one(
        "stock.lot",
        string="Lot/Serial Number",
        domain="[('product_id', '=', product_id)]",
    )
    has_lots = fields.Boolean(compute="_compute_has_lots")
    is_serial = fields.Boolean(compute="_compute_has_lots")
    lot_known = fields.Boolean(compute="_compute_has_lots")

    def _get_lost_item(self):
        line, quantity, extra = super()._get_lost_item()
        return line, quantity, {**extra, "lot_id": self.lot_id.id}

    @api.depends("order_line_id")
    def _compute_has_lots(self):
        for row in self:
            product = row.order_line_id.product_id
            row.has_lots = bool(row.lot_id) or (
                product.is_storable and product.tracking != "none"
            )
            row.is_serial = product.is_storable and product.tracking == "serial"
            # On a return it is what the customer has.
            row.lot_known = row.wizard_id.kind == "return" and bool(
                [lot for lot in row.order_line_id._pan_get_lots_out() if lot]
            )
