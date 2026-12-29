# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Rental",
    "summary": "Rent out goods: prices per period, what is free, pick-up and return, late costs, reports",
    "version": "19.0.1.4.0",
    "category": "Sales/Sales",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-rental",
    "description": """
<h3>Open source and community</h3>
<p>Open Rental is open source (LGPL-3). Discuss, report issues and contribute on GitHub:</p>
<ul>
<li><a href="https://github.com/pantalytics/odoo-open-rental" target="_blank">Repository</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-rental/issues" target="_blank">Issues</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-rental/discussions" target="_blank">Discussions</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-rental/pulls" target="_blank">Pull requests</a></li>
<li><a href="https://github.com/pantalytics/odoo-open-rental/blob/main/CONTRIBUTING.md" target="_blank">CONTRIBUTING.md</a></li>
</ul>
""",
    "license": "LGPL-3",
    "depends": ["sale_management"],
    "data": [
        "security/ir.model.access.csv",
        "security/pan_rental_security.xml",
        "data/pan_rental_period.xml",
        "data/ir_cron.xml",
        "wizard/handover_views.xml",
        "wizard/confirm_views.xml",
        "wizard/deposit_views.xml",
        "report/rental_document.xml",
        "report/delivery_list.xml",
        "report/rental_report_views.xml",
        "views/period_views.xml",
        "views/product_views.xml",
        "views/product_pricelist_views.xml",
        "views/handover_views.xml",
        "views/sale_order_views.xml",
        "views/sale_order_line_views.xml",
        "views/portal_templates.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "pan_rental/static/src/**/*",
            ("remove", "pan_rental/static/src/interactions/**/*"),
        ],
        "web.assets_frontend": ["pan_rental/static/src/interactions/**/*"],
    },
    "application": True,
    "installable": True,
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
}
