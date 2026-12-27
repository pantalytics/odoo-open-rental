# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta

from odoo.addons.pan_rental.tests.common import RentalCase
from odoo.tests import new_test_user


class PlannedCase(RentalCase):
    """Three rooms, made as in the list Materials so with the calendar of the company, and two photographers who work from 8 to 17 on weekdays. Amsterdam, 2031;
    ``start`` is Tuesday 14 January, 10:00."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = "Europe/Amsterdam"
        cls.calendar = cls.env["resource.calendar"].create(
            {
                "name": "Weekdays",
                "company_id": cls.company.id,
                "tz": "Europe/Amsterdam",
                "attendance_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Day",
                            "dayofweek": str(day),
                            "hour_from": 8,
                            "hour_to": 17,
                            "day_period": "morning",
                        },
                    )
                    for day in range(5)
                ],
            }
        )
        cls.company.resource_calendar_id = cls.calendar
        cls.room_role, cls.photo_role = cls.env["pan.planning.role"].create(
            [{"name": "Room"}, {"name": "Photographer"}]
        )
        cls.rooms = cls.env["resource.resource"].create(
            [
                {
                    "name": f"Room {number}",
                    "resource_type": "material",
                    "company_id": cls.company.id,
                    "tz": "Europe/Amsterdam",
                    "pan_role_ids": [(6, 0, cls.room_role.ids)],
                }
                for number in (101, 102, 103)
            ]
        )
        employees = cls.env["hr.employee"].create(
            [
                {
                    "name": name,
                    "company_id": cls.company.id,
                    "resource_calendar_id": cls.calendar.id,
                    "tz": "Europe/Amsterdam",
                    "work_email": f"{name.lower()}@example.com",
                }
                for name in ("Ann", "Bob")
            ]
        )
        cls.people = employees.resource_id
        cls.people.pan_role_ids = cls.photo_role
        cls.ann, cls.bob = cls.people
        cls.room = cls.make_planned("Deluxe Room", cls.room_role)
        cls.photo = cls.make_planned("Photographer", cls.photo_role)

    @classmethod
    def make_planned(cls, name, role, **vals):
        return cls.make_product(
            name,
            {cls.day: 100, cls.hour: 30},
            type="service",
            pan_is_planned=True,
            pan_planning_role_id=role.id,
            **vals,
        )

    def shift(self, resource, start=None, hours=8, **vals):
        start = start or self.start
        return self.env["pan.planning.shift"].create(
            {
                "resource_id": resource.id,
                "company_id": self.company.id,
                "start": start,
                "stop": start + timedelta(hours=hours),
                **vals,
            }
        )

    def leave(self, resource, start=None, days=1):
        start = start or self.start
        return self.env["resource.calendar.leaves"].create(
            {
                "name": "Off",
                "resource_id": resource.id,
                "company_id": self.company.id,
                "calendar_id": resource.calendar_id.id,
                "date_from": start,
                "date_to": start + timedelta(days=days),
                "time_type": "leave",
            }
        )

    def shifts(self, order):
        return self.env["pan.planning.shift"].search(
            [("sale_order_id", "=", order.id)], order="id"
        )

    def times(self, order):
        return {(shift.start, shift.stop) for shift in self.shifts(order)}

    def user(self, login, *groups):
        return new_test_user(
            self.env,
            login,
            groups=",".join(("base.group_user", *groups)),
            company_id=self.company.id,
            company_ids=[(6, 0, self.company.ids)],
        )


def utc(day, hour, month=1):
    """An hour on the clock of Amsterdam in the winter of 2031."""
    return datetime(2031, month, day, hour - 1)
