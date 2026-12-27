# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).


def migrate(cr, version):
    """Everything that was rented before had a pick-up, rooms as well. Those orders stay as they are: making the column
    here keeps Odoo from computing it, and with it the status of every old order."""
    cr.execute(
        "ALTER TABLE sale_order_line ADD COLUMN IF NOT EXISTS pan_has_pickup boolean"
    )
    cr.execute("UPDATE sale_order_line SET pan_has_pickup = true WHERE pan_is_rental")
