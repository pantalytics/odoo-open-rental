# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""The shortest rental was in hours only, now in the unit somebody chose. Whole days become days."""

from odoo.tools.sql import column_exists


def migrate(cr, version):
    if not column_exists(cr, "res_company", "pan_rental_min_hours"):
        return
    cr.execute(
        """
        ALTER TABLE res_company
            ADD COLUMN IF NOT EXISTS pan_rental_min_duration double precision,
            ADD COLUMN IF NOT EXISTS pan_rental_min_unit varchar
        """
    )
    cr.execute(
        """
        UPDATE res_company
           SET pan_rental_min_unit = CASE WHEN days THEN 'day' ELSE 'hour' END,
               pan_rental_min_duration = pan_rental_min_hours / CASE WHEN days THEN 24 ELSE 1 END
          FROM (
                SELECT id AS company, pan_rental_min_hours > 0 AND MOD(pan_rental_min_hours::numeric, 24) = 0 AS days
                  FROM res_company
               ) old
         WHERE company = id
        """
    )
