# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""What somebody in a hurry does at the counter."""

from datetime import datetime

from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, tagged

from .common import DAY
from .deposit_common import DepositCase


@tagged("post_install", "-at_install")
class TestCounter(DepositCase):
    def add(self, form, product, quantity=1):
        with form.order_line.new() as line:
            line.product_id = product
            line.product_uom_qty = quantity

    # ----------------------------------------------------------------------------------------------- by the night

    def test_one_night_is_one_night(self):
        cabin = self.make_product("Cabin", {self.night: 90})
        # 10:00 to 10:00, 15:00 to 11:00 and 23:30 to 0:30 in Amsterdam.
        for start, stop in (
            (datetime(2031, 1, 14, 9), datetime(2031, 1, 15, 9)),
            (datetime(2031, 1, 14, 14), datetime(2031, 1, 15, 10)),
            (datetime(2031, 1, 14, 22, 30), datetime(2031, 1, 14, 23, 30)),
        ):
            order = self.make_order(cabin, start=start, pan_rental_stop=stop)
            self.assertEqual(order.amount_total, 90)
            self.assertEqual(order.pan_rental_duration, "1 night")
            self.assertEqual(order.order_line.pan_rental_price_text, "1 × Night")
        order.pan_rental_stop += 2 * DAY
        self.assertEqual(order.amount_total, 270)
        self.assertEqual(order.pan_rental_duration, "3 nights")

    def test_the_form_counts_nights(self):
        cabin = self.make_product("Cabin", {self.night: 90})
        form = self.order_form()
        form.partner_id = self.partner
        self.assertEqual(form.pan_rental_duration, "1 day")
        self.add(form, cabin)
        self.assertEqual(form.pan_rental_duration, "1 night")
        self.assertEqual(form.tax_totals["total_amount_currency"], 90)

    def test_no_night_in_it(self):
        cabin = self.make_product("Cabin", {self.night: 90})
        order = self.make_order(cabin, days=0.25)
        self.assertEqual(order.amount_total, 90)
        self.assertEqual(order.pan_rental_duration, "6 hours")

    # --------------------------------------------------------------------------------------------- which product

    def test_what_is_rented_goes_first(self):
        protector = self.env["product.product"].create(
            {
                "name": "Chair Aprotector",
                "default_code": "Chair",
                "is_favorite": True,
                "taxes_id": False,
            }
        )
        for record, sold in (
            (self.chair, protector),
            (self.chair.product_tmpl_id, protector.product_tmpl_id),
        ):
            model = record.browse()
            domain = [("id", "in", (record | sold).ids)]
            rental = model.with_context(pan_rentable_first=True)

            def ids(model, name, **kwargs):
                return [pair[0] for pair in model.name_search(name, domain, **kwargs)]

            for name in ("chair", ""):
                self.assertEqual(ids(rental, name), [record.id, sold.id])
                self.assertEqual(ids(rental, name, limit=1), record.ids)
                self.assertEqual(ids(rental, name, limit=None), [record.id, sold.id])
            self.assertEqual(ids(model, "", limit=1), sold.ids)

            # The window with all of them, which is what a phone opens.
            def first(model, **kwargs):
                found = model.web_search_read(domain, {}, limit=1, **kwargs)
                return found["records"][0]["id"]

            self.assertEqual(first(model), sold.id)
            self.assertEqual(first(rental), record.id)
            self.assertEqual(first(rental, order="name desc"), record.id)

    def test_the_form_asks_for_it(self):
        arch = self.order_form()._view["tree"]
        contexts = [
            node.get("context")
            for node in arch.xpath("//field[@name='order_line']/list/field")
            if node.get("name") in ("product_id", "product_template_id")
        ] + arch.xpath(
            "//field[@name='order_line']/form//field[@name='product_id']/@context"
        )
        self.assertGreaterEqual(len(contexts), 3)
        for context in contexts:
            self.assertIn("'pan_rentable_first': parent.pan_is_rental", context)

    # ------------------------------------------------------------------------------------------------ the deposit

    def test_the_deposit_is_said_before_saving(self):
        form = self.order_form()
        form.partner_id = self.partner
        self.add(form, self.napkin)
        self.assertFalse(form.pan_total_deposit)
        self.add(form, self.chair, 2)
        self.assertEqual(form.tax_totals["total_amount_currency"], 5)
        self.assertEqual((form.pan_new_deposit, form.pan_total_deposit), (40, 45))
        order = form.save()
        self.assertEqual(order.amount_total, 45)
        self.assertFalse(order.pan_total_deposit)

    def test_the_deposit_of_what_changes(self):
        def expect(deposit, total):
            self.assertEqual(
                (form.pan_new_deposit, form.pan_total_deposit), (deposit, total)
            )
            order = form.save()
            self.assertEqual(self.deposit(order).price_total, deposit)
            self.assertEqual(order.amount_total, total)
            self.assertFalse(form.pan_total_deposit)

        order = self.make_order(self.chair, 2, days=1)
        form = Form(order)
        self.assertFalse(form.pan_total_deposit)
        with form.order_line.edit(0) as line:
            line.product_uom_qty = 3
        expect(60, 63)
        with form.order_line.edit(0) as line:
            line.product_uom_qty = 1
        expect(20, 21)
        self.drill.pan_deposit = 50
        with form.order_line.edit(0) as line:
            line.product_id = self.drill
        expect(50, 60)

    def test_a_deposit_that_was_taken_off(self):
        order = self.make_order(self.chair, 2, days=1)
        self.deposit(order).unlink()
        form = Form(order)
        with form.order_line.edit(0) as line:
            line.product_uom_qty = 3
        self.assertFalse(form.pan_total_deposit)
        self.assertEqual(form.save().amount_total, 3)

    # ---------------------------------------------------------------------------------------- numbers and dates

    def test_less_than_nothing(self):
        text = "Chair: the quantity has to be more than 0"
        with self.refused(ValidationError, text):
            self.make_order(self.chair, -1)
        order = self.make_order(self.chair, 2)
        with self.refused(ValidationError, text):
            order.order_line[0].product_uom_qty = -1
        # What is sold can go back, as in Odoo.
        order.order_line = [
            (0, 0, {"product_id": self.napkin.id, "product_uom_qty": -1})
        ]

    def test_nothing(self):
        text = "Chair: the quantity has to be more than 0"
        order = self.make_order(self.drill)
        form = Form(order)
        self.add(form, self.chair, 0)
        self.assertIn(text, form.pan_rental_warning)
        form.save()
        with self.refused(UserError, text):
            order.action_confirm()
        self.assertEqual(order.state, "draft")
        line = order.order_line.filtered(lambda line: line.product_id == self.chair)
        line.product_uom_qty = 1
        order.action_confirm()
        # Now it releases the chair.
        line.product_uom_qty = 0
        self.assertEqual(order.state, "sale")
        self.assertFalse(order.pan_rental_warning)
        order.order_line = [(0, 0, {"product_id": self.drill.id})]

    def test_no_return(self):
        form = self.order_form()
        form.partner_id = self.partner
        self.add(form, self.drill)
        form.pan_rental_stop = False
        self.assertEqual(form.pan_rental_warning, "Fill in the return.")
        form.pan_rental_stop = form.pan_rental_start + 2 * DAY
        self.assertFalse(form.pan_rental_warning)
        self.assertEqual(form.tax_totals["total_amount_currency"], 20)
        form.pan_rental_start = False
        self.assertEqual(form.pan_rental_warning, "Fill in the pick-up.")

    # -------------------------------------------------------------------------------------------------- the unit

    def test_the_unit_of_a_room(self):
        hour = self.env.ref("uom.product_uom_hour")
        unit = self.env.ref("uom.product_uom_unit")
        for model in ("product.template", "product.product"):
            room = self.env[model].new(
                {"name": "Room", "type": "service", "uom_id": hour}
            )
            room._onchange_unit_of_rental()
            self.assertEqual(room.uom_id, hour)
            room.pan_rent_ok = True
            room._onchange_unit_of_rental()
            self.assertEqual(room.uom_id, unit)
            dozen = self.env.ref("uom.product_uom_dozen")
            room.uom_id = dozen
            room._onchange_unit_of_rental()
            self.assertEqual(room.uom_id, dozen)

    def test_the_unit_that_is_in_use(self):
        """Ticking Rental does not make 10 units of the 10 hours somebody ordered."""
        # The unit is on the form for who works with units.
        self.env.user.group_ids += self.env.ref("uom.group_uom")
        hour = self.env.ref("uom.product_uom_hour")
        advice = self.env["product.product"].create(
            {"name": "Advice", "type": "service", "uom_id": hour.id}
        )
        order = self.make_order(self.drill)
        order.order_line = [
            Command.create({"product_id": advice.id, "product_uom_qty": 10})
        ]
        order.action_confirm()
        for record in (advice, advice.product_tmpl_id):
            form = Form(record)
            form.pan_rent_ok = True
            self.assertEqual(form.uom_id, hour)
        form.save()
        self.assertEqual(order.order_line[1].product_uom_id, hour)

    def test_hours_that_somebody_chose(self):
        # The unit is on the form for who works with units.
        self.env.user.group_ids += self.env.ref("uom.group_uom")
        hour = self.env.ref("uom.product_uom_hour")
        photographer = self.make_product("Photographer", {self.day: 90}, type="service")
        photographer.uom_id = hour
        form = Form(photographer.product_tmpl_id)
        form.type = "consu"
        form.type = "service"
        self.assertEqual(form.uom_id, hour)

    # -------------------------------------------------------------------------------------- no deposit account

    def test_no_account_is_said_before_sending(self):
        self.company.pan_deposit_account_id = False
        text = "Hire has no Deposit Account"
        form = self.order_form()
        form.partner_id = self.partner
        self.add(form, self.drill)
        self.assertFalse(form.pan_rental_warning)
        self.add(form, self.chair)
        self.assertIn(text, form.pan_rental_warning)
        order = form.save()
        self.assertIn(text, order.pan_rental_warning)
        self.company.pan_deposit_account_id = self.account
        self.assertFalse(order.pan_rental_warning)

    def test_no_account_is_not_paid_online(self):
        self.company.pan_deposit_account_id = False
        order = self.make_order(self.chair)
        with self.refused(UserError, "This cannot be paid online now"):
            order._pan_hold()
        self.make_order(self.drill)._pan_hold()
        self.assertFalse(order._pan_confirm_paid())
        self.assertEqual(order.activity_ids.summary, "Paid, but not confirmed")
        self.company.pan_deposit_account_id = self.account
        order._pan_hold()
        self.assertTrue(order.pan_hold_until)

    def test_the_deposit_with_tax(self):
        product = self.company._pan_get_deposit_product()
        product.taxes_id = self.env["account.tax"].create(
            {"name": "20%", "amount": 20, "company_id": self.company.id}
        )
        form = self.order_form()
        form.partner_id = self.partner
        self.add(form, self.chair, 2)
        self.assertEqual((form.pan_new_deposit, form.pan_total_deposit), (48, 50))
        order = form.save()
        self.assertEqual(order.amount_total, 50)
        with Form(order) as form:
            with form.order_line.edit(0) as line:
                line.product_uom_qty = 3
            self.assertEqual((form.pan_new_deposit, form.pan_total_deposit), (72, 75))
        self.assertEqual(order.amount_total, 75)
