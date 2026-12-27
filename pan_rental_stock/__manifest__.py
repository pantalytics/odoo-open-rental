# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Rental: Inventory",
    "summary": "Rented goods in stock: serial numbers, what is on the shelf and what is at customers",
    "version": "19.0.1.4.0",
    "category": "Sales/Sales",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-rental",
    "license": "LGPL-3",
    "depends": ["pan_rental", "sale_stock"],
    "data": [
        "security/ir.model.access.csv",
        "views/product_views.xml",
        "views/sale_order_views.xml",
        "views/handover_views.xml",
        "views/res_config_settings_views.xml",
        "report/rental_document.xml",
    ],
    "auto_install": True,
    "assets": {"web.assets_backend": ["pan_rental_stock/static/src/**/*"]},
    "installable": True,
    "uninstall_hook": "uninstall_hook",
}
