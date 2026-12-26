# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta

from odoo import api, fields, models
from odoo.addons.pan_rental.tools import to_utc, to_wall
from odoo.tools import format_date

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
FAR = timedelta(days=3 * 366)


class ResCompany(models.Model):
    _inherit = "res.company"

    pan_rental_min_hours = fields.Float(
        string="Shortest Rental", help="Hours. For the website."
    )
    pan_closed_mon = fields.Boolean(string="Monday")
    pan_closed_tue = fields.Boolean(string="Tuesday")
    pan_closed_wed = fields.Boolean(string="Wednesday")
    pan_closed_thu = fields.Boolean(string="Thursday")
    pan_closed_fri = fields.Boolean(string="Friday")
    pan_closed_sat = fields.Boolean(string="Saturday")
    pan_closed_sun = fields.Boolean(string="Sunday")

    _check_pan_rental_min = models.Constraint(
        "CHECK(pan_rental_min_hours >= 0)", "The shortest rental is 0 or more."
    )

    def _pan_is_closed(self, day):
        return self.sudo()[f"pan_closed_{DAYS[day.weekday()]}"]

    @api.model
    def _pan_read_wall(self, text):
        """What a date and time input sends, by the clock of the shop. None when it is not one."""
        try:
            return datetime.strptime(str(text or "")[:16], "%Y-%m-%dT%H:%M")
        except ValueError:
            return None

    def _pan_read_web_period(self, start, stop):
        """``(start, stop, problem)`` in UTC, of what a visitor sent. Without a period there is always a problem."""
        self.ensure_one()
        tz = self._pan_get_rental_tz()
        walls = self._pan_read_wall(start), self._pan_read_wall(stop)
        now = to_wall(fields.Datetime.now(), tz)
        if not all(walls):
            return None, None, self.env._("Choose a pick-up and a return.")
        if max(walls) > now + FAR or min(walls) < now - FAR:
            return None, None, self.env._("That is too far away.")
        start, stop = (to_utc(wall, tz) for wall in walls)
        return start, stop, self._pan_check_web_period(start, stop)

    def _pan_check_web_period(self, start, stop):
        """Why nobody can rent on the website in this period, or an empty text."""
        self.ensure_one()
        tz = self._pan_get_rental_tz()
        if stop <= start:
            return self.env._("The return has to be after the pick-up.")
        if start < fields.Datetime.now():
            return self.env._("The pick-up is in the past.")
        for moment in (start, stop):
            day = to_wall(moment, tz)
            if self._pan_is_closed(day):
                return self.env._(
                    "We are closed on %s.",
                    format_date(self.env, day.date(), date_format="EEEE d MMMM"),
                )
        shortest = self.sudo().pan_rental_min_hours
        if (stop - start).total_seconds() < shortest * 3600:
            return self.env._(
                "The shortest rental is %s.",
                self.env["sale.order"]._pan_format_hours(shortest),
            )
        return ""

    def _pan_propose_web_period(self, hours):
        """Something that can be rented, to start from: tomorrow at ten, for as long as the shortest price."""
        self.ensure_one()
        tz = self._pan_get_rental_tz()
        first = to_wall(fields.Datetime.now(), tz).replace(
            hour=10, minute=0, second=0, microsecond=0
        )
        length = timedelta(hours=max(hours, self.sudo().pan_rental_min_hours))
        for days in range(1, 8):
            start = first + timedelta(days=days)
            if self._pan_is_closed(start):
                continue
            stop = start + length
            for _day in range(7):
                if not self._pan_is_closed(stop):
                    break
                stop += timedelta(days=1)
            return to_utc(start, tz), to_utc(stop, tz)
        return to_utc(first + timedelta(days=1), tz), to_utc(
            first + timedelta(days=1) + length, tz
        )

    def _pan_format_web_period(self, start, stop):
        """For date and time inputs."""
        tz = self._pan_get_rental_tz()
        return {
            name: to_wall(moment, tz).strftime("%Y-%m-%dT%H:%M")
            for name, moment in (
                ("start", start),
                ("stop", stop),
                ("now", fields.Datetime.now()),
            )
        }
