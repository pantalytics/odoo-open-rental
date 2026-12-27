# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta

from odoo import api, fields, models
from odoo.addons.pan_rental.tools import (
    add_length,
    as_time,
    format_quantity,
    to_utc,
    to_wall,
)
from odoo.tools import format_date

# When somebody chooses days and no time.
OPEN, CLOSE = 10, 17
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WALL = "%Y-%m-%dT%H:%M"
FAR = timedelta(days=3 * 366)


class ResCompany(models.Model):
    _inherit = "res.company"

    pan_rental_min_duration = fields.Float(
        string="Shortest Rental", help="For the website. 0: any."
    )
    pan_rental_min_unit = fields.Selection(
        [("hour", "Hours"), ("day", "Days"), ("week", "Weeks"), ("month", "Months")],
        string="Shortest Rental Unit",
        default="hour",
    )
    pan_closed_mon = fields.Boolean(string="Monday")
    pan_closed_tue = fields.Boolean(string="Tuesday")
    pan_closed_wed = fields.Boolean(string="Wednesday")
    pan_closed_thu = fields.Boolean(string="Thursday")
    pan_closed_fri = fields.Boolean(string="Friday")
    pan_closed_sat = fields.Boolean(string="Saturday")
    pan_closed_sun = fields.Boolean(string="Sunday")

    _check_pan_rental_min = models.Constraint(
        "CHECK(pan_rental_min_duration >= 0)", "The shortest rental is 0 or more."
    )

    def _pan_is_closed(self, day):
        return self.sudo()[f"pan_closed_{DAYS[day.weekday()]}"]

    @api.model
    def _pan_read_wall(self, text):
        """What a date and time input sends, by the clock of the shop. None when it is not one."""
        try:
            return datetime.strptime(str(text or "")[:16], WALL)
        except ValueError:
            return None

    def _pan_read_web_period(self, start, stop, by_night=False):
        """``(start, stop, problem)`` in UTC, of what a visitor sent. Without a period there is always a problem.

        :param by_night: it is for what only has prices by the night
        """
        self.ensure_one()
        tz = self._pan_get_rental_tz()
        walls = self._pan_read_wall(start), self._pan_read_wall(stop)
        now = to_wall(fields.Datetime.now(), tz)
        if not all(walls):
            return None, None, self.env._("Choose a pick-up and a return.")
        if max(walls) > now + FAR or min(walls) < now - FAR:
            return None, None, self.env._("That is too far away.")
        start, stop = (to_utc(wall, tz) for wall in walls)
        return start, stop, self._pan_check_web_period(start, stop, by_night)

    def _pan_check_web_period(self, start, stop, by_night=False):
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
        if stop < self._pan_get_web_first_stop(start, by_night):
            return self.env._(
                "The shortest rental is %s.", self._pan_format_web_shortest()
            )
        return ""

    def _pan_get_web_first_stop(self, start, by_night=False):
        """The first moment to return what is picked up at ``start``. By the night a day is until the next day, whatever
        the hours."""
        company, tz = self.sudo(), self._pan_get_rental_tz()
        unit = company.pan_rental_min_unit or "hour"
        stop = add_length(start, company.pan_rental_min_duration, unit, tz)
        if by_night and unit != "hour":
            midnight = to_wall(stop, tz).replace(hour=0, minute=0, second=0)
            stop = max(start, to_utc(midnight, tz))
        return stop

    def _pan_format_web_shortest(self):
        """In the unit somebody chose: "2 weeks"."""
        company = self.sudo()
        count, unit = company.pan_rental_min_duration, company.pan_rental_min_unit
        if unit == "week":
            if count == 1:
                return self.env._("1 week")
            return self.env._("%s weeks", format_quantity(self.env, count))
        if unit == "month":
            if count == 1:
                return self.env._("1 month")
            return self.env._("%s months", format_quantity(self.env, count))
        return self.env["sale.order"]._pan_format_hours(
            count * (24 if unit == "day" else 1)
        )

    def _pan_propose_web_period(self, hours, night=None, by_night=False):
        """Something that can be rented, to start from: tomorrow at ten, for as long as the shortest price.

        :param night: the pick-up and the return time, when that price is by the night
        """
        self.ensure_one()
        tz = self._pan_get_rental_tz()
        today = to_wall(fields.Datetime.now(), tz).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        first = today + (as_time(night[0]) if night else timedelta(hours=OPEN))

        def get_stop(start):
            shortest = to_wall(
                self._pan_get_web_first_stop(to_utc(start, tz), by_night), tz
            )
            if not night:
                return max(start + timedelta(hours=hours), shortest)
            stop = start.replace(hour=0, minute=0)
            stop += timedelta(hours=hours) + as_time(night[1])
            while stop < shortest:
                stop += timedelta(days=1)
            return stop

        for days in range(1, 8):
            start = first + timedelta(days=days)
            if self._pan_is_closed(start):
                continue
            stop = get_stop(start)
            for _day in range(7):
                if not self._pan_is_closed(stop):
                    break
                stop += timedelta(days=1)
            return to_utc(start, tz), to_utc(stop, tz)
        start = first + timedelta(days=1)
        return to_utc(start, tz), to_utc(get_stop(start), tz)

    def _pan_read_web_days(self, first, last, cart, night=None, by_night=False):
        """The period of two days a visitor chose: ``{first, last, start, stop, problem}``, or None when they are not
        days.

        :param night: the pick-up and the return time, to read them as nights
        """
        self.ensure_one()
        tz = self._pan_get_rental_tz()
        days = [
            isinstance(day, str) and self._pan_read_wall(f"{day[:10]}T00:00")
            for day in (first, last)
        ]
        if not all(days):
            return None
        result = dict(zip(("first", "last"), (str(day.date()) for day in days)))
        if cart.pan_is_rental:
            # One period per cart, with its own hours.
            period = cart.pan_rental_start, cart.pan_rental_stop
            if [to_wall(moment, tz).date() for moment in period] == [
                day.date() for day in days
            ]:
                walls = [to_wall(moment, tz) for moment in period]
                return result | self._pan_read_web_walls(walls, by_night)
        now = to_wall(fields.Datetime.now(), tz)
        start = days[0] + (as_time(night[0]) if night else timedelta(hours=OPEN))
        if start < now and start.date() == now.date():
            start = now.replace(minute=0, second=0) + timedelta(hours=1)
        stop = days[1] + (as_time(night[1]) if night else timedelta(hours=OPEN))
        if night:
            if days[0] == days[1] and stop <= start < now + FAR:
                # Somebody who chooses one day sleeps there.
                stop += timedelta(days=1)
        elif days[0] == days[1]:
            stop = max(
                days[1] + timedelta(hours=CLOSE),
                start + timedelta(hours=1),
            )
        return result | self._pan_read_web_walls((start, stop), by_night)

    def _pan_format_web_length(self, start, stop):
        """How long a period is on the clock: "2 days"."""
        tz = self._pan_get_rental_tz()
        length = to_wall(stop, tz) - to_wall(start, tz)
        return self.env["sale.order"]._pan_format_hours(length.total_seconds() / 3600)

    def _pan_count_web_nights(self, start, stop, period):
        """How many nights this is, 0 when ``period`` is not by the night or somebody comes early or leaves late."""
        if not period._pan_is_by_night():
            return 0
        first, last = (
            to_wall(moment, self._pan_get_rental_tz()) for moment in (start, stop)
        )
        midnight = {"hour": 0, "minute": 0, "second": 0}
        if first < first.replace(**midnight) + as_time(
            period.pickup_time
        ) or last > last.replace(**midnight) + as_time(period.return_time):
            return 0
        return (last.date() - first.date()).days

    def _pan_read_web_walls(self, walls, by_night=False):
        start, stop, problem = self._pan_read_web_period(
            *(wall.strftime(WALL) for wall in walls), by_night
        )
        return {"start": start, "stop": stop, "problem": problem}

    def _pan_get_web_calendar(self):
        """What the calendar of the shop needs to know, the same for every product."""
        self.ensure_one()
        company = self.sudo()
        now = to_wall(fields.Datetime.now(), self._pan_get_rental_tz())
        return {
            "now": now.strftime(WALL),
            "far": (now + FAR).strftime(WALL),
            # Monday is 1, as in the browser.
            "closed": [
                number
                for number, day in enumerate(DAYS, 1)
                if company[f"pan_closed_{day}"]
            ],
            "shortest": [
                company.pan_rental_min_duration,
                company.pan_rental_min_unit or "hour",
            ],
        }

    def _pan_format_web_period(self, start, stop):
        """For date and time inputs."""
        tz = self._pan_get_rental_tz()
        return {
            name: to_wall(moment, tz).strftime(WALL)
            for name, moment in (("start", start), ("stop", stop))
        }
