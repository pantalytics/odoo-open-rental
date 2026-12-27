# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Rooms and services that waited for a pick-up that nobody does go by the clock from now on. What was picked up
    is still returned."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["sale.order"].search(
        [
            ("pan_is_rental", "=", True),
            ("state", "=", "sale"),
            ("order_line.product_id.type", "=", "service"),
        ]
    )._pan_refresh_status()
