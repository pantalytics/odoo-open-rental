# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields


def post_init_hook(env):
    """Rentals that are running or still to come get their shifts now. What does not fit becomes an open shift."""
    lines = env["sale.order.line"].search(
        [
            ("pan_is_rental", "=", True),
            ("state", "=", "sale"),
            ("pan_rental_stop", ">", fields.Datetime.now()),
        ]
    )
    lines.order_id._pan_take(refuse=False)
