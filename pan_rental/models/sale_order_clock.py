# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class SaleOrder(models.Model):
    """A room, a storage unit or an insurance: nobody picks it up, so the order goes by the clock."""

    _inherit = "sale.order"

    def _pan_goes_by_clock(self):
        """Nothing to hand over at all. With a drill on the order the pick-up of the drill says how far it is."""
        self.ensure_one()
        lines = self._pan_get_rental_lines()
        return bool(lines) and not any(
            line._pan_has_pickup() or line._pan_get_picked() > 0 for line in lines
        )

    def _pan_get_clock_status(self):
        self.ensure_one()
        now = fields.Datetime.now()
        if self.pan_rental_stop <= now:
            return "returned"
        return "return" if self.pan_rental_start <= now else "pickup"

    @api.model
    def _pan_cron_clock(self):
        """Every hour: rentals without a pick-up that started or ended since."""
        now = fields.Datetime.now()
        orders = self.search(
            [
                ("state", "=", "sale"),
                ("order_line.product_id.type", "=", "service"),
                "|",
                "&",
                ("pan_rental_status", "=", "pickup"),
                ("pan_rental_start", "<=", now),
                "&",
                ("pan_rental_status", "=", "return"),
                ("pan_rental_stop", "<=", now),
            ]
        ).filtered(lambda order: order._pan_goes_by_clock())
        orders._pan_refresh_status()

    def _pan_refresh_status(self):
        """The status depends on the time, and what is delivered depends on the status."""
        self.env.add_to_compute(self._fields["pan_rental_status"], self)
        self._recompute_recordset(["pan_rental_status"])
        self.modified(["pan_rental_status", "pan_can_pickup", "pan_can_return"])
