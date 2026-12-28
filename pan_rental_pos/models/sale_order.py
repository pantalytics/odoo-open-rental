# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _pan_refuse_till(self):
        """The till books a deposit as income and delivers the goods for good. See DESIGN, decision 42."""
        for order in self.sudo():
            if order.pan_is_rental:
                raise UserError(
                    self.env._(
                        "%s is a rental. Take the payment from the sales order.",
                        order.name,
                    )
                )

    def load_sale_order_from_pos(self, config_id):
        """The till shows this as a message, before it asks to settle or for a down payment."""
        self._pan_refuse_till()
        return super().load_sale_order_from_pos(config_id)
