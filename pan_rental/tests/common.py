# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import random
from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, new_test_user

DAY = timedelta(days=1)


class RentalCase(TransactionCase):
    """A company in Amsterdam without taxes, in 2031 so that nothing is late by itself."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create(
            {
                "name": "Hire",
                "currency_id": cls.env.ref("base.EUR").id,
                "pan_rental_tz": "Europe/Amsterdam",
                "pan_late_margin_hours": 1.0,
            }
        )
        cls.env["account.chart.template"].try_loading(
            "generic_coa", company=cls.company, install_demo=False
        )
        cls.company.currency_id = cls.env.ref("base.EUR")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.env = cls.env(
            context={
                **cls.env.context,
                "allowed_company_ids": cls.company.ids,
                "tracking_disable": False,
            }
        )
        cls.company = cls.company.with_env(cls.env)
        cls.partner = cls.env["res.partner"].create({"name": "Customer"})
        ref = cls.env.ref
        cls.hour = ref("pan_rental.period_hour")
        cls.half_day = ref("pan_rental.period_half_day")
        cls.day = ref("pan_rental.period_day")
        cls.night = ref("pan_rental.period_night")
        cls.week = ref("pan_rental.period_week")
        cls.month = ref("pan_rental.period_month")
        cls.drill = cls.make_product("Drill", {cls.day: 10, cls.week: 50}, pieces=2)
        cls.chair = cls.make_product("Chair", {cls.day: 1}, pieces=200)
        cls.napkin = cls.env["product.product"].create(
            {"name": "Napkin", "list_price": 3, "taxes_id": False}
        )
        # Tuesday 10:00 in Amsterdam, winter.
        cls.start = datetime(2031, 1, 14, 9, 0)

    @classmethod
    def make_product(cls, name, prices, pieces=0, **vals):
        product = cls.env["product.product"].create(
            {
                "name": name,
                "pan_rent_ok": True,
                "sale_ok": False,
                "taxes_id": False,
                "pan_preparation_hours": 0,
                **vals,
            }
        )
        product.pan_rental_pieces = pieces
        cls.env["pan.rental.price"].create(
            [
                {
                    "product_tmpl_id": product.product_tmpl_id.id,
                    "period_id": period.id,
                    "price": price,
                }
                for period, price in prices.items()
            ]
        )
        return product

    @classmethod
    def make_order(
        cls, product=None, quantity=1, start=None, days=3, confirm=False, **vals
    ):
        start = start or cls.start
        order = cls.env["sale.order"].create(
            {
                "partner_id": cls.partner.id,
                "company_id": cls.company.id,
                "pan_is_rental": True,
                "pan_rental_start": start,
                "pan_rental_stop": start + timedelta(days=days),
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": (product or cls.drill).id,
                            "product_uom_qty": quantity,
                        },
                    )
                ],
                **vals,
            }
        )
        if confirm:
            order.action_confirm()
        return order

    def order_form(self, order=None):
        if order:
            return Form(order)
        return Form(self.env["sale.order"].with_context(default_pan_is_rental=True))

    def hand_over(self, order, kind, quantity=None, date=None, charge=True):
        """As somebody does it in the dialog."""
        action = (
            order.action_pan_pickup() if kind == "pickup" else order.action_pan_return()
        )
        wizard = Form(self.env[action["res_model"]].with_context(**action["context"]))
        if date:
            wizard.date = date
        if quantity is not None:
            with wizard.line_ids.edit(0) as line:
                line.quantity = quantity
        if kind == "return" and wizard.late_costs:
            wizard.charge_late = charge
        wizard = wizard.save()
        wizard.action_apply()
        return wizard

    def free(self, product, start=None, days=3, order=None):
        start = start or self.start
        return product._pan_get_free(
            start, start + timedelta(days=days), self.company, order=order
        )[product]

    def invoice(self, order):
        invoice = order._create_invoices()
        invoice.action_post()
        return invoice

    def random_orders(self, products, count, seed):
        """Confirmed orders around now, picked up or not, late or not. What does not fit is made to fit first and
        moved after: then some are short."""
        rand = random.Random(seed)
        now = fields.Datetime.now().replace(microsecond=0)
        orders = self.env["sale.order"]
        for __ in range(count):
            product = rand.choice(products)
            try:
                with self.env.cr.savepoint():
                    order = self.make_order(
                        product,
                        rand.randint(1, 3),
                        start=now + timedelta(hours=rand.randint(-60, 200)),
                        days=rand.randint(1, 5),
                        confirm=True,
                    )
                    if rand.random() < 0.4:
                        self.hand_over(order, "pickup")
                        if rand.random() < 0.3:
                            self.hand_over(order, "return", 1)
            except UserError:
                continue
            orders |= order
        return orders

    def check_short(self, orders):
        """The filter finds the orders that are short, and no other. Gives how many of both."""
        self.env.flush_all()
        self.env.invalidate_all()
        now = fields.Datetime.now()
        waiting = orders.filtered(
            lambda order: order.pan_can_pickup and order.pan_rental_stop > now
        )
        short = waiting.filtered("pan_is_short")
        self.env.invalidate_all()
        found = self.env["sale.order"].search(
            [("pan_is_short", "=", True), ("id", "in", orders.ids)]
        )
        self.assertEqual(set(found.ids), set(short.ids))
        return len(short), len(waiting - short)

    def make_past(self, order, ago=DAY, days=1):
        """An order that was confirmed in time and whose period is over."""
        stop = fields.Datetime.now().replace(microsecond=0) - ago
        order.write(
            {"pan_rental_start": stop - timedelta(days=days), "pan_rental_stop": stop}
        )

    def biller(self, login):
        """Only invoices. Odoo's own Events for sales opens no order for who may not read registrations, so with that
        installed they get those as well."""
        groups = "account.group_account_invoice"
        if "event_sale" in self.env.registry._init_modules:
            groups += ",event.group_event_registration_desk"
        return self.salesman(login, groups)

    def salesman(self, login, group="sales_team.group_sale_salesman"):
        return new_test_user(
            self.env,
            login,
            groups=f"base.group_user,{group}",
            company_id=self.company.id,
            company_ids=[(6, 0, self.company.ids)],
        )
