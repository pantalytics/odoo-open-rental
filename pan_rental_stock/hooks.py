# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
def uninstall_hook(env):
    """The location and what lies there stay: they are the company's stock. The lines of a pick-up count again as
    Odoo does without this module."""
    env["sale.order.line"].search(
        [("pan_is_rental", "=", True)]
    )._compute_qty_delivered_method()
