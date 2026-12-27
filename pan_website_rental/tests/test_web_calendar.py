# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta

from psycopg2 import IntegrityError

from odoo.tests import tagged
from odoo.tools import mute_logger
from odoo.tools.misc import file_path

from .common import WebRentalCase


@tagged("post_install", "-at_install")
class TestWebCalendar(WebRentalCase):
    def setUp(self):
        super().setUp()
        self.authenticate(None, None)

    def days(self, product=None, quantity=1):
        return self.ask(
            "/shop/rent/days", product_id=(product or self.bike).id, quantity=quantity
        )

    def date(self, day):
        return str((self.tuesday + timedelta(days=day)).date())

    def test_taken_days(self):
        """W12: a day without any moment left; days only, not how many or whose."""
        self.make_order(self.bike, 1, start=self.utc(10), days=3, confirm=True)
        self.assertEqual(self.days(), [])
        self.assertEqual(self.days(quantity=2), [self.date(1), self.date(2)])
        self.make_order(self.bike, 1, start=self.utc(10, day=1), days=3, confirm=True)
        self.assertEqual(self.days(), [self.date(2)])
        # More than there are is not a matter of days.
        self.assertEqual(self.days(quantity=3), [])

    def test_preparation(self):
        """Back in the evening and a day in the workshop: the next one waits for it."""
        self.bike.pan_rental_pieces = 1
        self.make_order(self.bike, 1, start=self.utc(10), days=1, confirm=True)
        self.assertEqual(self.days(), [])
        self.bike.pan_preparation_hours = 24
        # From the day before, for this one, to the day after, for the next.
        self.assertEqual(self.days(), [self.date(0), self.date(1)])

    def test_a_quotation_takes_nothing(self):
        self.make_order(self.bike, 2, start=self.utc(10), days=3)
        self.assertEqual(self.days(), [])

    def test_own_cart(self):
        """What is in the cart counts for this visitor, not for another."""
        self.make_order(self.bike, 1, start=self.utc(10), days=3, confirm=True)
        self.rent(self.at(10, day=8), self.at(13, day=8))
        taken = [self.date(1), self.date(2)]
        self.assertEqual(self.days(), taken)
        self.assertEqual(self.ask("/shop/rent/days"), [])
        self.opener.cookies.clear()
        self.authenticate(None, None)
        self.assertEqual(self.days(), [])

    def test_cart_days(self):
        """The calendar of the cart is about what is in it."""
        self.assertEqual(self.ask("/shop/rent/days"), [])
        self.rent(quantity=2)
        self.assertEqual(self.ask("/shop/rent/days"), [])
        self.make_order(self.bike, 1, start=self.utc(10, day=5), days=3, confirm=True)
        self.assertEqual(self.ask("/shop/rent/days"), [self.date(6), self.date(7)])

    def test_hidden(self):
        """What a visitor cannot see says nothing."""
        self.make_order(self.bike, 2, start=self.utc(10), days=3, confirm=True)
        self.assertTrue(self.days())
        self.assertEqual(self.days(self.helmet), [])
        self.assertEqual(self.ask("/shop/rent/days", product_id=99999999), [])
        self.assertTrue(self.days(quantity=-5))
        self.bike.website_published = False
        self.assertEqual(self.days(), [])

    def test_another_company(self):
        """The same product, rented out by somebody else's shop."""
        self.make_order(self.bike, 2, start=self.utc(10), days=3, confirm=True)
        self.assertTrue(self.days())
        other = self.env["res.company"].create({"name": "Other"})
        self.website.user_id.sudo().write(
            {"company_ids": [(4, other.id)], "company_id": other.id}
        )
        self.website.company_id = other
        self.assertEqual(self.days(), [])

    def test_shortest(self):
        """W14: in the unit somebody chose, by the clock on the wall."""
        company = self.company

        def say(count, unit, start, stop):
            company.write(
                {"pan_rental_min_duration": count, "pan_rental_min_unit": unit}
            )
            return company._pan_read_web_period(start, stop)[2]

        self.assertIn("2 weeks", say(2, "week", self.at(10), self.at(10, day=13)))
        self.assertFalse(say(2, "week", self.at(10), self.at(10, day=14)))
        self.assertIn("1 month", say(1, "month", self.at(10), self.at(10, day=29)))
        self.assertFalse(say(1, "month", self.at(10), self.at(10, day=30)))
        self.assertIn("2 days", say(2, "day", self.at(10), self.at(9, day=2)))
        # The night the clock goes forward has 23 hours, and is a day.
        year = datetime.now().year + 1
        sunday = datetime(year, 3, 31)
        sunday -= timedelta(days=(sunday.weekday() + 1) % 7)
        walls = [
            (sunday + timedelta(days=day, hours=10)).strftime("%Y-%m-%dT%H:%M")
            for day in (-1, 0)
        ]
        self.assertFalse(say(1, "day", *walls))
        self.assertTrue(say(24, "hour", *walls))
        start, stop = company._pan_propose_web_period(1)
        self.assertFalse(company._pan_check_web_period(start, stop))
        with (
            mute_logger("odoo.sql_db"),
            self.assertRaises(IntegrityError),
            self.cr.savepoint(),
        ):
            company.pan_rental_min_duration = -1
            self.env.flush_all()

    def test_shortest_from_hours(self):
        """W15: whole days in hours become days, the rest stays hours."""
        path = file_path("pan_website_rental/migrations/19.0.1.3.0/pre-migrate.py")
        scope = {}
        with open(path) as script:
            exec(compile(script.read(), path, "exec"), scope)
        other = self.env["res.company"].create({"name": "Other"})
        self.env.flush_all()
        self.cr.execute("ALTER TABLE res_company ADD COLUMN pan_rental_min_hours float")
        self.cr.execute(
            "UPDATE res_company SET pan_rental_min_hours = CASE id WHEN %s THEN 48 WHEN %s THEN 1.5 ELSE 0 END",
            [self.company.id, other.id],
        )
        scope["migrate"](self.cr, "19.0.1.2.0")
        self.env.invalidate_all()
        got = [
            (company.pan_rental_min_duration, company.pan_rental_min_unit)
            for company in (self.company, other)
        ]
        self.assertEqual(got, [(2, "day"), (1.5, "hour")])
