# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.tools import SQL


class RentalGuard(models.Model):
    """One row per product, written by everybody who is about to take pieces of it.

    Two people who confirm the last piece in the same second do not see each other's order. They do meet on this row:
    the second waits, and is then refused by PostgreSQL because the row changed. Odoo runs the request again, and that
    time the order of the first is there.
    """

    _name = "pan.rental.guard"
    _description = "Rental Guard"
    _log_access = False

    taken = fields.Integer(required=True, default=0)

    @api.model
    def _take(self, products):
        """Holds the products until the end of the transaction."""
        if products:
            self.env.cr.execute(
                SQL(
                    """
                    INSERT INTO pan_rental_guard (id, taken)
                         SELECT id, 1 FROM unnest(%s) AS id ORDER BY id
                    ON CONFLICT (id) DO UPDATE SET taken = pan_rental_guard.taken + 1
                    """,
                    sorted(products.ids),
                )
            )
