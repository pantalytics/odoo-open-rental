# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Rental: Comparison",
    "summary": "Comparing products in the shop shows what renting costs, with its period",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-rental",
    "license": "LGPL-3",
    "depends": ["pan_website_rental", "website_sale_comparison"],
    "data": ["views/templates.xml"],
    "assets": {
        "web.assets_frontend": [
            "pan_website_rental_comparison/static/src/js/*",
        ],
    },
    "auto_install": True,
    "installable": True,
}
