# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Rental: Website",
    "summary": "Rent on the website: pick a period, see the price and what is free, pay",
    "version": "19.0.1.3.0",
    "category": "Website/Website",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-rental",
    "license": "LGPL-3",
    "depends": ["pan_rental", "website_sale"],
    "data": [
        "security/rules.xml",
        "views/product_views.xml",
        "views/res_config_settings_views.xml",
        "views/templates.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "pan_website_rental/static/src/interactions/*",
        ],
        "website.website_builder_assets": [
            "pan_website_rental/static/src/website_builder/*",
        ],
    },
    "auto_install": True,
    "installable": True,
}
