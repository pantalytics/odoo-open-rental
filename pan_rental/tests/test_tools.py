# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime
from types import SimpleNamespace

from odoo.tests import BaseCase, tagged

from ..tools import count_periods, late_costs, most_at_once, to_utc, to_wall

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
        self.assertEqual(self.count((2031, 1, 14, 12), (2031, 1, 16, 10), night), 3)
        self.assertEqual(self.count((2031, 1, 14, 16), (2031, 1, 16, 14), night), 3)
        self.assertEqual(self.count((2031, 1, 14, 17), (2031, 1, 14, 20), night), 1)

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
