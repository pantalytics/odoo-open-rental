# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
def migrate(cr, version):
    """Until now everything was brought back to where the order is from."""
    cr.execute(
        """
        UPDATE pan_rental_handover handover
           SET warehouse_id = orders.warehouse_id
          FROM sale_order orders
         WHERE orders.id = handover.order_id
           AND handover.warehouse_id IS NULL
           AND handover.kind != 'lost'
        """
    )
