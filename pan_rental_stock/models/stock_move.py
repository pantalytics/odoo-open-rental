# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class StockMove(models.Model):
    _inherit = "stock.move"

    pan_handover_id = fields.Many2one(
        "pan.rental.handover",
        string="Pick-up or Return",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="set null",
    )
