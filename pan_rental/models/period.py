# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class RentalPeriod(models.Model):
    _name = "pan.rental.period"
    _description = "Rental Period"
    _order = "unit_order, duration, id"

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    duration = fields.Integer(
        required=True,
        default=1,
        help="0: a fixed price, however long the rental takes.",
    )
    unit = fields.Selection(
        [
            ("hour", "Hours"),
            ("day", "Days"),
            ("week", "Weeks"),
            ("month", "Months"),
            ("year", "Years"),
        ],
        required=True,
        default="day",
    )
    unit_order = fields.Integer(compute="_compute_unit_order", store=True)
    overnight = fields.Boolean(
        string="By the Night",
        help="Counts nights: from the pick-up time to the return time the next day.",
    )
    pickup_time = fields.Float(string="Pick-up Time", default=16.0)
    return_time = fields.Float(default=10.0)

    _check_duration = models.Constraint(
        "CHECK(duration >= 0)", "A duration is 0 or more."
    )
    _check_times = models.Constraint(
        "CHECK(pickup_time >= 0 AND pickup_time < 24 AND return_time >= 0 AND return_time < 24)",
        "A time is between 0:00 and 23:59.",
    )

    @api.depends("unit", "duration")
    def _compute_unit_order(self):
        """The shortest first, a fixed price last."""
        units = ["hour", "day", "week", "month", "year"]
        for period in self:
            if not period.duration:
                period.unit_order = len(units)
            else:
                period.unit_order = units.index(period.unit) if period.unit else 0
