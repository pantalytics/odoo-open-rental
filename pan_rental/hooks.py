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
    # Our way of counting what was delivered goes. What was rented keeps the number it has; a quotation is delivered
    # as Odoo does it. In SQL: the fields that decide are still there, and would give ours again.
    env["sale.order.line"].flush_model()
    env.cr.execute(
        """
        UPDATE sale_order_line line
           SET qty_delivered_method = CASE
                   WHEN orders.state IN ('draft', 'sent') AND template.type = 'consu'
                        AND line.is_expense IS NOT TRUE AND %s
                   THEN 'stock_move' ELSE 'manual' END
          FROM sale_order orders, product_product product, product_template template
         WHERE orders.id = line.order_id AND product.id = line.product_id
           AND template.id = product.product_tmpl_id
           AND line.qty_delivered_method = 'pan_rental'
        """,
        ["move_ids" in env["sale.order.line"]],
    )
    env["sale.order.line"].invalidate_model()
