# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Rental: Planning",
    "summary": "Rent out rooms, storage units and people: free when they are free in Planning, with a shift per rental",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-rental",
    "license": "LGPL-3",
    "depends": ["pan_rental", "pan_planning_sale"],
    "data": [
        "views/product_views.xml",
        "views/sale_order_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "auto_install": True,
    "installable": True,
}
