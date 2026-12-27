# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo.tests import tagged

from .common import DAY, RentalCase


@tagged("post_install", "-at_install")
class TestDeliveryList(RentalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env["res.partner"].create(
            {
                "name": "Building Site",
                "type": "delivery",
                "parent_id": cls.partner.id,
                "street": "Harbour 7",
                "city": "Rotterdam",
                "phone": "+31 10 000 0000",
            }
        )

    def test_by_day_and_time(self):
        late = self.make_order(
            self.chair, 40, start=self.start + timedelta(hours=5), confirm=True
        )
        early = self.make_order(self.drill, partner_shipping_id=self.site.id)
        early.order_line = [
            (0, 0, {"product_id": self.napkin.id, "product_uom_qty": 6})
        ]
        early.action_confirm()
        before = self.make_order(
            self.chair, 10, start=self.start - 3 * DAY, confirm=True
        )
        self.hand_over(before, "pickup")
        quotation = self.make_order(self.chair, 1)
        days = (late | early | before | quotation)._pan_get_stops()
        self.assertEqual([day for day, _stops in days], ["Tuesday 14 January 2031"])
        self.assertEqual(
            [
                (stop["order"], stop["kind"], [row[:2] for row in stop["rows"]])
                for stop in days[0][1]
            ],
            [
                (early, "pickup", [("Drill", "1"), ("Napkin", "6")]),
                (before, "return", [("Chair", "10")]),
                (late, "pickup", [("Chair", "40")]),
            ],
        )

    def test_what_is_still_open(self):
        order = self.make_order(self.chair, 40, confirm=True)
        self.hand_over(order, "pickup", 30)
        self.hand_over(order, "return", 5)
        rows = [
            stop["rows"][0][1] for _day, day in order._pan_get_stops() for stop in day
        ]
        self.assertEqual(rows, ["10", "25"])

    def test_the_clock_of_the_company(self):
        """23:30 UTC is the next day in Amsterdam."""
        start = self.start.replace(hour=23, minute=30)
        order = self.make_order(self.drill, start=start, confirm=True)
        [(day, [stop])] = order._pan_get_stops()
        self.assertEqual(day, "Wednesday 15 January 2031")
        self.assertIn("12:30", stop["time"])

    def test_on_paper(self):
        order = self.make_order(
            self.drill, partner_shipping_id=self.site.id, confirm=True
        )
        for report in ("pan_rental.report_delivery_list", "pan_rental.report_rental"):
            html = str(
                self.env["ir.qweb"]._render(
                    report, {"docs": order, "doc_ids": order.ids}
                )
            )
            self.assertIn("Harbour 7", html)
            self.assertIn("+31 10 000 0000", html)
