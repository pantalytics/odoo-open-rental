# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
def post_init_hook(env):
    """The clock of the companies that are there already, written down so that it does not move with somebody's
    own setting."""
    for company in env["res.company"].search([("pan_rental_tz", "=", False)]):
        tz = company._pan_get_rental_tz()
        if tz != "UTC":
            company.pan_rental_tz = tz


def uninstall_hook(env):
    """The periods we shipped go with their table. Deleting them as records first, as Odoo does with what a module
    shipped, fails on the prices that use them."""
    env["ir.model.data"].search(
        [("module", "=", "pan_rental"), ("model", "=", "pan.rental.period")]
    ).unlink()
