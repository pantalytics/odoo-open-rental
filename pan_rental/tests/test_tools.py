# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import date, datetime
from types import SimpleNamespace

from odoo.tests import BaseCase, tagged

from ..tools import (
    add_length,
    count_periods,
    full_days,
    late_costs,
    most_at_once,
    to_utc,
    to_wall,
)

TZ = "Europe/Amsterdam"


def period(unit, duration=1, overnight=False):
    return SimpleNamespace(
        unit=unit,
        duration=duration,
        overnight=overnight,
        pickup_time=16.0,
        return_time=10.0,
    )


@tagged("post_install", "-at_install")
class TestTools(BaseCase):
    def count(self, start, stop, kind):
        """``start`` and ``stop`` as the clock on the wall shows them."""
        return count_periods(
            to_utc(datetime(*start), TZ), to_utc(datetime(*stop), TZ), kind, TZ
        )

    def test_days(self):
        day = period("day")
        self.assertEqual(self.count((2031, 1, 14, 10), (2031, 1, 15, 10), day), 1)
        self.assertEqual(self.count((2031, 1, 14, 10), (2031, 1, 15, 10, 5), day), 2)
        self.assertEqual(self.count((2031, 1, 14, 10), (2031, 1, 14, 11), day), 1)
        self.assertEqual(
            self.count((2031, 1, 14, 10), (2031, 1, 18, 9), period("day", 2)), 2
        )

    def test_days_over_the_clock_change(self):
        """The night of 30 March 2031 is an hour shorter, that of 26 October an hour longer."""
        day = period("day")
        self.assertEqual(self.count((2031, 3, 29, 10), (2031, 3, 31, 10), day), 2)
        self.assertEqual(self.count((2031, 10, 25, 10), (2031, 10, 27, 10), day), 2)
        # An hour stays an hour.
        self.assertEqual(
            self.count((2031, 10, 25, 10), (2031, 10, 26, 10), period("hour")), 25
        )

    def test_months(self):
        month = period("month")
        self.assertEqual(self.count((2031, 1, 31, 10), (2031, 2, 28, 10), month), 1)
        self.assertEqual(self.count((2031, 1, 31, 10), (2031, 3, 1, 10), month), 2)
        self.assertEqual(self.count((2031, 1, 1, 10), (2032, 1, 1, 10), month), 12)
        self.assertEqual(
            self.count((2031, 1, 1, 10), (2032, 1, 1, 10), period("year")), 1
        )

    def test_nights(self):
        night = period("day", overnight=True)
        self.assertEqual(self.count((2031, 1, 14, 16), (2031, 1, 16, 10), night), 2)
        self.assertEqual(self.count((2031, 1, 14, 12), (2031, 1, 16, 10), night), 2)
        self.assertEqual(self.count((2031, 1, 14, 16), (2031, 1, 16, 14), night), 2)
        self.assertEqual(self.count((2031, 1, 14, 17), (2031, 1, 14, 20), night), 1)
        # 23:30 and 0:30 in Amsterdam: the clock on the wall says which day it is, not UTC.
        self.assertEqual(
            self.count((2031, 1, 14, 23, 30), (2031, 1, 16, 0, 30), night), 2
        )
        weekend = period("day", 3, overnight=True)
        self.assertEqual(self.count((2031, 1, 17, 9), (2031, 1, 20, 18), weekend), 1)
        self.assertEqual(self.count((2031, 1, 17, 9), (2031, 1, 21, 9), weekend), 2)

    def test_wall_and_back(self):
        moment = datetime(2031, 7, 1, 8)
        self.assertEqual(to_wall(moment, TZ), datetime(2031, 7, 1, 10))
        self.assertEqual(to_utc(to_wall(moment, TZ), TZ), moment)

    def test_most_at_once(self):
        uses = [(1, 3, 80), (3, 5, 80), (4, 6, 10)]
        self.assertEqual(most_at_once(uses, 0, 9), 90)
        self.assertEqual(most_at_once(uses, 0, 3), 80)
        self.assertEqual(most_at_once(uses, 5, 6), 10)
        self.assertEqual(most_at_once(uses, 6, 9), 0)

    def test_late_costs(self):
        self.assertEqual(late_costs(27, 15, 4), 27)
        # Three hours and some seconds, at the counter.
        self.assertEqual(late_costs(27 + 50 / 3600, 15, 4), 27)
        self.assertEqual(late_costs(27 + 70 / 3600, 15, 4), 30)
        self.assertEqual(late_costs(23, 15, 4), 15)
        self.assertEqual(late_costs(0, 15, 4), 0)
        self.assertEqual(late_costs(2.5, 0, 4), 12)
        self.assertEqual(late_costs(30, 15, 0), 15)

    def test_add_length(self):
        """By the clock on the wall, also over the change of the clock and a short month."""

        def add(start, count, unit):
            stop = add_length(to_utc(datetime(*start), TZ), count, unit, TZ)
            return to_wall(stop, TZ)

        self.assertEqual(add((2031, 3, 29, 10), 1, "day"), datetime(2031, 3, 30, 10))
        self.assertEqual(add((2031, 3, 29, 10), 24, "hour"), datetime(2031, 3, 30, 11))
        self.assertEqual(add((2031, 3, 29, 10), 2, "week"), datetime(2031, 4, 12, 10))
        self.assertEqual(add((2031, 1, 31, 10), 1, "month"), datetime(2031, 2, 28, 10))
        self.assertEqual(add((2031, 1, 14, 10), 1.5, "day"), datetime(2031, 1, 15, 22))

    def test_full_days(self):
        """Only a day without any moment left, and together counts too."""

        def moment(day, hour, month=1):
            return to_utc(datetime(2031, month, day, hour), TZ)

        def days(uses, room=0, start=moment(1, 0), stop=moment(31, 0)):
            return sorted(full_days(uses, room, start, stop, TZ))

        away = (moment(14, 10), moment(17, 9), 1)
        self.assertEqual(days([away]), [date(2031, 1, 15), date(2031, 1, 16)])
        self.assertFalse(days([away], room=1))
        # Two after each other, without a hole.
        self.assertEqual(
            days(
                [(moment(14, 0), moment(14, 12), 1), (moment(14, 12), moment(15, 0), 1)]
            ),
            [date(2031, 1, 14)],
        )
        # Two pieces, both away on one day only.
        self.assertEqual(
            days([away, (moment(16, 0), moment(20, 0), 1)], room=1), [date(2031, 1, 16)]
        )
        # What is left of today is gone.
        self.assertEqual(
            days([away], start=moment(15, 11)), [date(2031, 1, 15), date(2031, 1, 16)]
        )
        # The day of 23 hours.
        self.assertEqual(
            days(
                [(moment(30, 0, 3), moment(31, 0, 3), 1)],
                start=moment(1, 0, 3),
                stop=moment(30, 0, 4),
            ),
            [date(2031, 3, 30)],
        )
