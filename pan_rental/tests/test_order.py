# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from psycopg2.errors import CheckViolation

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tools import mute_logger

from .common import DAY, RentalCase


@tagged("post_install", "-at_install")
class TestOrder(RentalCase):
    def invoice(self, order):
        invoice = order._create_invoices()
        invoice.action_post()
        return invoice

    def test_new_order_has_a_period_and_a_price(self):
        with self.order_form() as form:
            form.partner_id = self.partner
            with form.order_line.new() as line:
                line.product_template_id = self.drill.product_tmpl_id
                line.product_id = self.drill
                self.assertEqual(line.price_unit, 10)
        order = form.save()
        self.assertTrue(order.pan_is_rental)
        self.assertTrue(order.order_line.pan_is_rental)
        self.assertEqual(order.pan_rental_stop - order.pan_rental_start, DAY)
        self.assertEqual(order.pan_rental_duration, "1 day")
        self.assertEqual(order.pan_rental_status, "draft")

    def test_period_in_the_form(self):
        with self.order_form() as form:
            form.partner_id = self.partner
            with form.order_line.new() as line:
                line.product_id = self.drill
            form.pan_rental_start = self.start
            self.assertEqual(form.pan_rental_stop, self.start + DAY)
            form.pan_rental_stop = self.start + 6 * DAY
            with form.order_line.edit(0) as line:
                self.assertEqual(line.price_unit, 50)

    def test_period_has_to_be_right(self):
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.make_order(pan_rental_stop=False)
        with (
            self.assertRaises(CheckViolation),
            mute_logger("odoo.sql_db"),
            self.env.cr.savepoint(),
        ):
            self.make_order(days=-1)
        order = self.make_order()
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            order.pan_rental_start = False

    def test_sold_on_the_same_order(self):
        order = self.make_order()
        order.order_line = [
            (0, 0, {"product_id": self.napkin.id, "product_uom_qty": 4})
        ]
        napkins = order.order_line[1]
        self.assertFalse(napkins.pan_is_rental)
        self.assertEqual(napkins.price_unit, 3)
        order.action_confirm()
        self.hand_over(order, "pickup")
        self.hand_over(order, "return", charge=False)
        self.assertEqual(order.pan_rental_status, "returned")

    def test_ordinary_order_is_left_alone(self):
        self.drill.write({"sale_ok": True, "list_price": 99})
        order = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [(0, 0, {"product_id": self.drill.id})],
            }
        )
        self.assertFalse(order.pan_rental_start)
        self.assertFalse(order.pan_rental_status)
        self.assertFalse(order.order_line.pan_is_rental)
        self.assertEqual(order.order_line.price_unit, 99)
        order.action_confirm()
        self.assertFalse(order.pan_can_pickup)

    def test_quotation_template(self):
        # The field is only there for who may use templates.
        self.env.user.group_ids += self.env.ref(
            "sale_management.group_sale_order_template"
        )
        template = self.env["sale.order.template"].create(
            {
                "name": "Party",
                "sale_order_template_line_ids": [
                    (0, 0, {"product_id": self.chair.id, "product_uom_qty": 20}),
                ],
            }
        )
        with self.order_form() as form:
            form.partner_id = self.partner
            form.sale_order_template_id = template
        line = form.save().order_line
        self.assertTrue(line.pan_is_rental)
        self.assertEqual((line.product_uom_qty, line.price_unit), (20, 1))

    def test_copy(self):
        order = self.make_order(confirm=True)
        self.make_past(order, ago=300 * DAY, days=3)
        self.drill.pan_late_price_day = 15
        self.hand_over(order, "pickup", date=order.pan_rental_start)
        self.hand_over(order, "return", date=order.pan_rental_stop + 2 * DAY)
        self.assertEqual(len(order.order_line), 2)
        self.drill.product_tmpl_id.pan_rental_price_ids.price = 12
        copy = order.copy()
        self.assertEqual(copy.pan_rental_status, "draft")
        self.assertEqual(len(copy.order_line), 1)
        self.assertEqual(copy.order_line.qty_delivered, 0)
        self.assertGreater(copy.pan_rental_start, fields.Datetime.now())
        self.assertLess(copy.pan_rental_start, fields.Datetime.now() + 2 * DAY)
        self.assertAlmostEqual(
            (copy.pan_rental_stop - copy.pan_rental_start).total_seconds(),
            3 * 86400,
            delta=3700,
        )
        # Three days, or a week when that is cheaper: both cost 12 now.
        self.assertEqual(copy.order_line.price_unit, 12)

    def test_copy_keeps_a_period_to_come(self):
        order = self.make_order()
        self.assertEqual(order.copy().pan_rental_start, self.start)

    def test_cancel_draft_confirm(self):
        order = self.make_order(quantity=2, confirm=True)
        order.action_cancel()
        self.assertEqual(order.pan_rental_status, "cancel")
        order.action_draft()
        self.assertEqual(order.amount_untaxed, 60)
        self.make_order(quantity=1, confirm=True)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.action_confirm()
        order.order_line.product_uom_qty = 1
        order.action_confirm()
        self.assertEqual(order.amount_untaxed, 30)

    def test_longer_before_the_invoice(self):
        order = self.make_order(confirm=True)
        order.pan_rental_stop = self.start + 6 * DAY
        self.assertEqual(order.amount_untaxed, 50)

    def test_longer_after_the_invoice(self):
        order = self.make_order(quantity=2, days=2, confirm=True)
        self.invoice(order)
        order.pan_rental_stop = self.start + 3 * DAY
        line, longer = order.order_line
        self.assertEqual(line.price_unit, 20)
        self.assertEqual((longer.price_unit, longer.product_uom_qty), (10, 2))
        self.assertIn("Drill", longer.name)
        self.assertEqual(order.amount_untaxed, 60)
        # Again: the same line, not a second one.
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [20, 20])
        # And back: nothing extra.
        order.pan_rental_stop = self.start + 2 * DAY
        self.assertEqual(order.amount_untaxed, 40)
        # Invoiced as well, then longer: only what is new.
        order.pan_rental_stop = self.start + 3 * DAY
        self.invoice(order)
        order.pan_rental_stop = self.start + 4 * DAY
        self.assertEqual(order.order_line.mapped("price_unit"), [20, 10, 10])
        self.assertEqual(self.invoice(order).amount_untaxed, 20)

    def test_shorter_after_the_invoice(self):
        order = self.make_order(confirm=True)
        self.invoice(order)
        order.pan_rental_stop = self.start + DAY
        self.assertEqual(order.amount_untaxed, 30)
        self.assertIn("invoiced already", order.message_ids[0].body)

    def test_more_pieces_after_a_longer_rental(self):
        order = self.make_order(days=2, confirm=True)
        self.invoice(order)
        order.pan_rental_stop = self.start + 3 * DAY
        order.order_line[0].product_uom_qty = 2
        self.assertEqual(order.amount_untaxed, 60)

    def test_locked(self):
        order = self.make_order(confirm=True)
        order.action_lock()
        with self.assertRaisesRegex(UserError, "locked"):
            order.pan_rental_stop = self.start + DAY

    def test_invoice_says_the_period(self):
        order = self.make_order(confirm=True)
        name = self.invoice(order).invoice_line_ids.name
        self.assertIn("01/14/2031", name)
        self.assertIn("10:00", name)

    def test_rented_or_sold_is_decided_before(self):
        self.drill.sale_ok = True
        order = self.make_order()
        order.order_line.pan_is_rental = False
        order.order_line.pan_is_rental = True
        order.action_confirm()
        with self.assertRaises(UserError):
            order.order_line.pan_is_rental = False

    def test_period_on_a_line_is_that_of_the_order(self):
        """What the timeline writes, both at once."""
        order = self.make_order(confirm=True)
        order.order_line.write(
            {
                "pan_rental_start": self.start + 10 * DAY,
                "pan_rental_stop": self.start + 16 * DAY,
            }
        )
        self.assertEqual(order.pan_rental_start, self.start + 10 * DAY)
        self.assertEqual(order.pan_rental_stop, self.start + 16 * DAY)
        self.assertEqual(order.order_line.price_unit, 50)

    def test_late_filters(self):
        order = self.make_order(confirm=True)
        orders = self.env["sale.order"]
        self.assertNotIn(order, orders.search([("pan_is_late", "=", True)]))
        order.write(
            {
                "pan_rental_start": fields.Datetime.now() - timedelta(hours=2),
                "pan_rental_stop": fields.Datetime.now() + DAY,
            }
        )
        self.assertTrue(order.pan_is_late)
        self.assertIn(order, orders.search([("pan_is_late", "=", True)]))
        self.hand_over(order, "pickup")
        self.assertFalse(order.pan_is_late)
        self.assertEqual(order.pan_next_action_date, order.pan_rental_stop)

    def test_catalog(self):
        order = self.make_order()
        domain = order._get_product_catalog_domain()
        found = self.env["product.product"].search(domain)
        self.assertIn(self.drill, found)
        self.assertNotIn(self.napkin, found)
        self.assertEqual(
            order._get_product_catalog_order_data(self.chair)[self.chair.id]["price"], 3
        )

    def test_portal_and_documents(self):
        order = self.make_order(confirm=True)
        for report in ("sale.report_saleorder", "pan_rental.report_rental"):
            html = self.env["ir.actions.report"]._render_qweb_html(report, order.ids)[0]
            self.assertIn("Drill", html.decode())
            self.assertIn("01/14/2031 10:00", html.decode())

    def test_settings(self):
        settings = Form(self.env["res.config.settings"])
        settings.pan_late_price_day = 25
        settings.save().execute()
        self.assertEqual(self.company.pan_late_price_day, 25)
        product = Form(
            self.env["product.template"].with_context(default_pan_rent_ok=True)
        )
        self.assertEqual(product.pan_late_price_day, 25)
