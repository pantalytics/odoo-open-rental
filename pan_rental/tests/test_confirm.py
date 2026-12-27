# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, timedelta
from unittest.mock import patch

from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import DAY, RentalCase


@tagged("post_install", "-at_install")
class TestConfirm(RentalCase):
    """Confirming what is not free, not complete, or in the past."""

    def setUp(self):
        super().setUp()
        self.boss = self.salesman("boss", "sales_team.group_sale_manager")

    def press(self, order, user):
        """The Confirm button."""
        return (
            order.with_user(user).with_context(validate_analytic=True).action_confirm()
        )

    def test_administrator_confirms_anyway(self):
        first = self.make_order(quantity=1, confirm=True)
        order = self.make_order(quantity=2)
        action = self.press(order, self.boss)
        self.assertEqual(order.state, "draft")
        dialog = (
            self.env[action["res_model"]].with_user(self.boss).browse(action["res_id"])
        )
        line = dialog.line_ids
        self.assertEqual((line.asked, line.free, line.short), (2, 1, 1))
        self.assertEqual(line.order_ids, first)
        dialog.action_confirm()
        self.assertEqual(order.state, "sale")
        self.assertTrue(order.pan_is_short)
        message = order.message_ids.filtered(lambda m: "not enough" in (m.body or ""))
        self.assertIn(first.name, message.body)
        self.assertEqual(message.author_id, self.boss.partner_id)

    def test_what_fits_asks_nothing(self):
        order = self.make_order()
        self.press(order, self.boss)
        self.assertEqual(order.state, "sale")

    def test_salesperson_is_refused(self):
        self.make_order(quantity=1, confirm=True)
        user = self.salesman("sales", "sales_team.group_sale_salesman_all_leads")
        order = self.make_order(quantity=2)
        for context in ({}, {"pan_confirm_short": True}):
            with (
                self.assertRaisesRegex(UserError, "Not enough free"),
                self.env.cr.savepoint(),
            ):
                self.press(order.with_context(**context), user)
        with self.assertRaises(AccessError):
            self.env["pan.rental.confirm"].with_user(user).create(
                {"order_id": order.id}
            )

    def test_not_by_a_program_or_as_superuser(self):
        self.make_order(quantity=1, confirm=True)
        order = self.make_order(quantity=2)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.with_user(self.boss).action_confirm()
        order = order.with_user(self.boss).sudo()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.with_context(
                validate_analytic=True, pan_confirm_short=True
            ).action_confirm()
        self.assertFalse(order._pan_confirm_paid())

    def test_worse_in_the_meantime(self):
        self.make_order(quantity=1, confirm=True)
        order = self.make_order(quantity=2)
        action = self.press(order, self.boss)
        self.make_order(quantity=1, confirm=True)
        dialog = (
            self.env[action["res_model"]].with_user(self.boss).browse(action["res_id"])
        )
        again = dialog.action_confirm()
        self.assertEqual(order.state, "draft")
        dialog = dialog.browse(again["res_id"])
        self.assertEqual(dialog.line_ids.short, 2)
        dialog.action_confirm()
        self.assertEqual(order.state, "sale")

    def test_nothing_to_rent(self):
        order = self.make_order()
        order.order_line.product_uom_qty = 0
        with (
            self.assertRaisesRegex(UserError, "add what is rented"),
            self.env.cr.savepoint(),
        ):
            order.action_confirm()
        order.order_line.unlink()
        with (
            self.assertRaisesRegex(UserError, "add what is rented"),
            self.env.cr.savepoint(),
        ):
            order.action_confirm()

    def test_without_pieces_is_not_returned(self):
        order = self.make_order(confirm=True)
        order.order_line.product_uom_qty = 0
        self.assertEqual(order.pan_rental_status, "pickup")
        self.assertFalse(order.pan_can_pickup)

    def test_dates_first(self):
        order = self.make_order(quantity=5)
        self.assertIn("5 asked", order.pan_rental_warning)
        now = fields.Datetime.now()
        order.write({"pan_rental_start": now - 2 * DAY, "pan_rental_stop": now + DAY})
        self.assertEqual(order.pan_rental_warning, "The pick-up is in the past.")
        order.write({"pan_rental_start": now - timedelta(minutes=20)})
        self.assertIn("5 asked", order.pan_rental_warning)
        form = self.order_form()
        form.partner_id = self.partner
        form.pan_rental_stop = form.pan_rental_start - DAY
        self.assertEqual(form.pan_rental_warning, "The return is before the pick-up.")

    def test_signed_and_gone(self):
        self.make_order(quantity=1, confirm=True)
        order = self.make_order(quantity=2)
        order.with_context(sale_include_signature=True)._validate_order()
        self.assertEqual(order.state, "draft")
        self.assertIn("Signed", order.activity_ids.summary)

    def test_due_and_then_late(self):
        orders = self.env["sale.order"]
        for minutes, due, late in (
            (-30, False, False),
            (30, True, False),
            (90, False, True),
        ):
            now = fields.Datetime.now()
            pickup = self.make_order(self.chair, confirm=True)
            pickup.write(
                {
                    "pan_rental_start": now - timedelta(minutes=minutes),
                    "pan_rental_stop": now + DAY,
                }
            )
            back = self.make_order(self.chair, confirm=True)
            back.write(
                {
                    "pan_rental_start": now - DAY,
                    "pan_rental_stop": now - timedelta(minutes=minutes),
                }
            )
            self.hand_over(back, "pickup", date=back.pan_rental_start)
            for order in (pickup, back):
                self.assertEqual((order.pan_is_due, order.pan_is_late), (due, late))
                for name, value in (("pan_is_due", due), ("pan_is_late", late)):
                    self.assertEqual(
                        bool(orders.search([(name, "=", True), ("id", "=", order.id)])),
                        value,
                    )
                    self.assertEqual(
                        bool(
                            orders.search([(name, "=", False), ("id", "=", order.id)])
                        ),
                        not value,
                    )

    def test_copy_when_the_clock_goes_forward(self):
        """13:00 on the day after is an hour sooner than it seems on 30 March 2031, and over already at 13:30."""
        order = self.make_order(start=datetime(2031, 3, 25, 12, 0), days=1)
        now = datetime(2031, 3, 30, 11, 30)
        with patch.object(fields.Datetime, "now", lambda: now):
            copy = order.copy()
        self.assertEqual(copy.pan_rental_start, datetime(2031, 3, 31, 11, 0))
        self.assertEqual(copy.pan_rental_stop, datetime(2031, 4, 1, 11, 0))

    def test_product_made_on_the_order(self):
        """An empty database: somebody types the first product on the order itself."""
        form = self.order_form()
        form.partner_id = self.partner
        form.pan_rental_start = self.start
        form.pan_rental_stop = self.start + DAY
        view = self.env["sale.order"].get_view(
            self.env.ref("sale.view_order_form").id, "form"
        )
        contexts = [
            field.get("context", "")
            for field in etree.fromstring(view["arch"]).xpath(
                "//field[@name='order_line']//field[@name='product_id' or @name='product_template_id']"
            )
        ]
        contexts = [context for context in contexts if context]
        self.assertEqual(len(contexts), 3)
        for context in contexts:
            self.assertIn("'default_pan_rent_ok': parent.pan_is_rental", context)
        made = self.env["product.template"].with_context(
            default_pan_rent_ok=True, default_sale_ok=False
        )
        template = made.browse(made.name_create("Tent")[0])
        self.assertTrue(template.pan_rent_ok)
        with form.order_line.new() as line:
            line.product_id = template.product_variant_id
        self.assertEqual(form.pan_rental_warning, "Tent has no rental price.")
        self.assertTrue(form.save().order_line.pan_is_rental)

    def test_weekend(self):
        """Friday afternoon to Monday morning is one weekend."""
        weekend = self.env.ref("pan_rental.period_weekend")
        tent = self.make_product("Tent", {weekend: 60})
        friday = datetime(2031, 1, 17, 14, 0)
        order = self.make_order(tent, start=friday)
        order.pan_rental_stop = datetime(2031, 1, 20, 8, 0)
        self.assertEqual(order.amount_untaxed, 60)
        order.pan_rental_stop = datetime(2031, 1, 20, 17, 0)
        self.assertEqual(order.amount_untaxed, 60)
        order.pan_rental_stop = datetime(2031, 1, 21, 8, 0)
        self.assertEqual(order.amount_untaxed, 120)

    def test_none_at_all(self):
        self.drill.write({"pan_rental_pieces": 0, "pan_none_left": True})
        order = self.make_order()
        self.assertEqual(order.pan_rental_warning, "Drill: there are none.")
        self.assertEqual(order.pan_none_product_id, self.drill)
        self.assertEqual(order.action_pan_set_pieces()["res_id"], self.drill.id)
        self.drill.pan_rental_pieces = 1
        self.make_order(confirm=True)
        order.invalidate_recordset()
        self.assertIn("0 free in this period", order.pan_rental_warning)
        self.assertFalse(order.pan_none_product_id)

    def test_away(self):
        line = self.make_order(quantity=2, confirm=True).order_line
        self.make_past(line.order_id)
        self.assertFalse(line.pan_is_overdue)
        self.hand_over(line.order_id, "pickup", date=line.pan_rental_start)
        self.assertTrue(line.pan_is_overdue)
        self.hand_over(line.order_id, "return")
        self.assertFalse(line.pan_is_overdue)

    def test_undone_late_return_leaves_no_line(self):
        self.drill.pan_late_price_day = 15
        order = self.make_order(confirm=True)
        self.make_past(order)
        self.hand_over(order, "pickup", date=order.pan_rental_start)
        self.hand_over(order, "return")
        self.assertEqual(len(order.order_line), 2)
        order.order_line[0].pan_handover_ids.filtered(
            lambda handover: handover.kind == "return"
        ).action_undo()
        self.assertEqual(len(order.order_line), 1)

    def test_the_price_came_later(self):
        """The product had no price when somebody typed it on the order: not confirmed for nothing."""
        tent = self.make_product("Tent", {})
        order = self.make_order(tent, days=1)
        with (
            self.assertRaisesRegex(UserError, "no rental price"),
            self.env.cr.savepoint(),
        ):
            order.action_confirm()
        self.env["pan.rental.price"].create(
            {
                "product_tmpl_id": tent.product_tmpl_id.id,
                "period_id": self.day.id,
                "price": 60,
            }
        )
        self.env.invalidate_all()
        self.assertEqual(
            order.pan_rental_warning, "Tent has a price now. Update the prices."
        )
        with (
            self.assertRaisesRegex(UserError, "Update the prices"),
            self.env.cr.savepoint(),
        ):
            order.action_confirm()
        order.action_pan_new_prices()
        self.assertEqual(order.amount_untaxed, 60)
        self.assertFalse(order.pan_rental_warning)
        order.order_line.price_unit = 0
        self.assertFalse(order.pan_has_new_price)
        order.action_confirm()
        self.assertEqual(order.amount_untaxed, 0)
