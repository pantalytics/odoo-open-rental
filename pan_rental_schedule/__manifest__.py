# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Open Rental: Schedule",
    "summary": "A timeline of what is rented: a row per product or per piece",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "author": "Pantalytics B.V.",
    "website": "https://github.com/pantalytics/odoo-open-rental",
    "license": "LGPL-3",
    # pan_web_gantt is in https://github.com/pantalytics/odoo-open-planning
    "depends": ["pan_rental", "pan_web_gantt"],
    "data": ["views/schedule_views.xml"],
    "auto_install": True,
    "installable": True,
}
