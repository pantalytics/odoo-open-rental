# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json

from odoo.tests import tagged
from odoo.tools import SQL

from .common import RentalCase


@tagged("post_install", "-at_install")
class TestReport(RentalCase):
    def rows(self, order):
        self.env.flush_all()
        return self.env["pan.rental.report"].search([("order_id", "=", order.id)])

    def test_per_day(self):
        # From 10:00 to 9:00 is on four days of the calendar.
        order = self.make_order(quantity=2, days=3 - 1 / 24, confirm=True)
        rows = self.rows(order)
        self.assertEqual(len(rows), 4)
        self.assertAlmostEqual(sum(rows.mapped("price")), order.amount_untaxed)
        self.assertEqual(sum(rows.mapped("quantity")), 8)
        self.assertEqual(len(set(rows.ids)), 4)
        self.assertEqual(str(min(rows.mapped("date"))), "2031-01-14")

    def test_costs_on_the_product(self):
        order = self.make_order(confirm=True)
        order._create_invoices().action_post()
        order.pan_rental_stop = self.start.replace(day=20)
        rows = self.rows(order)
        self.assertEqual(rows.product_id, self.drill)
        self.assertAlmostEqual(sum(rows.mapped("price")), 50)

    def test_dozens(self):
        order = self.make_order(self.chair, 2, days=0.5)
        order.order_line.product_uom_id = self.env.ref("uom.product_uom_dozen")
        self.assertEqual(self.rows(order).quantity, 24)

    def test_costs_and_currency(self):
        """What it cost to come back late is on the day of the return, and money is in that of the company."""
        order = self.make_order(days=2, confirm=True)
        line = order.order_line
        order.currency_rate = 2
        vals = order._pan_prepare_cost_line(line, "late", "Late", 30, 3)
        self.env["sale.order.line"].sudo().create(vals)
        rows = self.rows(order)
        late = rows.filtered(lambda row: row.kind == "late")
        self.assertEqual(late.product_id, self.drill)
        self.assertEqual(late.date, max((rows - late).mapped("date")))
        self.assertEqual(late.quantity, 0)
        self.assertAlmostEqual(late.price, 45)
        self.assertAlmostEqual(
            sum((rows - late).mapped("price")), line.price_subtotal / 2
        )

    def plan(self, measure):
        """The plan of PostgreSQL for a total: every node of it."""
        [(plan,)] = self.env.execute_query(
            SQL(
                "EXPLAIN (FORMAT JSON) SELECT SUM(%s) FROM (%s) report",
                SQL.identifier(measure),
                self.env["pan.rental.report"]._table_query,
            )
        )
        nodes = [(json.loads(plan) if isinstance(plan, str) else plan)[0]["Plan"]]
        for node in nodes:
            nodes += node.get("Plans", [])
        return nodes

    def test_cheap_to_plan(self):
        """An estimate of 1,000 days per order line makes PostgreSQL compile every query, which takes seconds; with 10 the
        pivot still does."""
        nodes = self.plan("price")
        [lines] = [node for node in nodes if node["Node Type"] == "ProjectSet"]
        [total] = [node for node in nodes if node["Node Type"] == "Nested Loop"][:1]
        self.assertLessEqual(total["Plan Rows"], lines["Plan Rows"])

    def test_reads_what_is_asked(self):
        """The amount needs no product and no unit; the pieces do."""
        price = {node.get("Relation Name") for node in self.plan("price")} - {None}
        self.assertEqual(price, {"sale_order_line", "sale_order", "res_company"})
        self.assertIn(
            "uom_uom", {node.get("Relation Name") for node in self.plan("quantity")}
        )
