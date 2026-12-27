# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo.addons.pan_rental.tests.common import RentalCase
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import Form, tagged


@tagged("post_install", "-at_install")
class TestTimesheet(RentalCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = cls.env["hr.employee"].create(
            {"name": "Employee", "company_id": cls.company.id}
        )
        cls.project = cls.env["project.project"].create(
            {
                "name": "Rental work",
                "company_id": cls.company.id,
                "allow_billable": True,
                "allow_timesheets": True,
            }
        )
        service = {
            "type": "service",
            "service_policy": "delivered_timesheet",
            "project_id": cls.project.id,
        }
        cls.photographer = cls.make_product(
            "Photographer",
            {cls.day: 100},
            service_tracking="task_global_project",
            **service,
        )
        cls.setup = cls.env["product.product"].create(
            {
                "name": "Setup",
                "list_price": 50,
                "taxes_id": False,
                "service_tracking": "task_global_project",
                **service,
            }
        )

    def work(self, line, hours, **vals):
        return self.env["account.analytic.line"].create(
            {
                "name": "Work",
                "project_id": line.task_id.project_id.id,
                "task_id": line.task_id.id,
                "employee_id": self.employee.id,
                "unit_amount": hours,
                **vals,
            }
        )

    def make_mixed(self):
        order = self.make_order(
            order_line=[
                Command.create({"product_id": self.drill.id}),
                Command.create({"product_id": self.setup.id, "product_uom_qty": 2}),
            ]
        )
        order.action_confirm()
        return order

    def test_a_service_beside_a_rental(self):
        """Its hours are invoiced, and they do not pick up the drill."""
        order = self.make_mixed()
        drill, setup = order.order_line
        self.assertFalse(setup.pan_is_rental)
        self.assertEqual(setup.task_id.project_id, self.project)
        self.assertEqual(setup.task_id.allocated_hours, 2)
        self.assertFalse(drill.task_id)
        self.work(setup, 3)
        self.assertEqual((setup.qty_delivered, setup.qty_to_invoice), (3, 3))
        self.assertEqual(order.pan_rental_status, "pickup")
        self.assertEqual(drill.qty_delivered, 0)
        invoice = self.invoice(order)
        self.assertEqual(invoice.amount_untaxed, 3 * 50 + 30)
        # The buttons on the order.
        self.assertTrue(order.show_project_button)
        self.assertTrue(order.show_hours_recorded_button)

    def test_invoice_hours_of_a_period(self):
        order = self.make_mixed()
        setup = order.order_line[1]
        self.work(setup, 3, date="2031-01-14")
        self.work(setup, 5, date="2031-02-14")
        wizard = (
            self.env["sale.advance.payment.inv"]
            .with_context(active_model="sale.order", active_ids=order.ids)
            .create(
                {
                    "advance_payment_method": "delivered",
                    "date_start_invoice_timesheet": "2031-02-01",
                    "date_end_invoice_timesheet": "2031-02-28",
                }
            )
        )
        wizard.create_invoices()
        lines = order.invoice_ids.invoice_line_ids
        self.assertEqual(
            lines.filtered(lambda line: line.product_id == self.setup).quantity, 5
        )

    def test_a_rented_service_costs_its_period(self):
        """Eight hours of work on a day that is rented for 100 is 100, also when the invoice is made for some days."""
        order = self.make_order(self.photographer, days=1, confirm=True)
        line = order.order_line
        self.assertTrue(line.task_id)
        self.assertEqual(line.task_id.allocated_hours, 0)
        self.work(line, 8)
        self.assertEqual(line.qty_delivered_method, "pan_rental")
        self.assertEqual(line.qty_delivered, 0)
        self.assertTrue(order.show_hours_recorded_button)
        self.make_past(order)
        self.assertEqual(order.pan_rental_status, "returned")
        self.assertEqual((line.qty_delivered, line.qty_to_invoice), (1, 1))
        line._recompute_qty_to_invoice("2031-01-01", "2031-01-31")
        self.assertEqual(line.qty_to_invoice, 1)
        self.assertEqual(self.invoice(order).amount_untaxed, 100)

    def test_a_project_of_its_own(self):
        self.photographer.service_tracking = "task_in_project"
        self.photographer.project_id = False
        order = self.make_order(self.photographer, confirm=True)
        self.assertEqual(order.project_count, 1)
        self.assertEqual(order.project_ids.allocated_hours, 0)
        self.assertEqual(order.order_line.task_id.project_id, order.project_ids)

    def test_milestones_do_not_count_what_is_rented(self):
        self.env.user.group_ids |= self.env.ref("project.group_project_milestone")
        self.photographer.service_policy = "delivered_milestones"
        self.photographer.service_tracking = "task_in_project"
        self.photographer.project_id = False
        order = self.make_order(self.photographer, confirm=True)
        order.project_ids.milestone_ids.is_reached = True
        self.assertEqual(order.order_line.qty_delivered_method, "pan_rental")
        self.assertEqual(order.order_line.qty_delivered, 0)

    def test_the_task_is_due_at_the_return(self):
        order = self.make_order(self.photographer, confirm=True)
        task = order.order_line.task_id
        self.assertEqual(task.date_deadline, order.pan_rental_stop)
        order.pan_rental_stop += timedelta(days=1)
        self.assertEqual(task.date_deadline, order.pan_rental_stop)
        # A date somebody chose stays.
        chosen = order.pan_rental_start
        task.date_deadline = chosen
        order.pan_rental_stop += timedelta(days=1)
        self.assertEqual(task.date_deadline, chosen)

    def test_with_a_pick_up(self):
        """Hours do not pick anything up, somebody does."""
        self.photographer.pan_service_pickup = True
        order = self.make_order(self.photographer, confirm=True)
        self.work(order.order_line, 8)
        self.assertEqual(order.pan_rental_status, "pickup")
        self.hand_over(order, "pickup")
        self.assertEqual(order.order_line.qty_delivered, 1)
        self.assertEqual(order.pan_rental_status, "return")
        with self.assertRaises(UserError):
            order._action_cancel()

    def test_on_the_form(self):
        with self.order_form() as form:
            form.partner_id = self.partner
            with form.order_line.new() as line:
                line.product_id = self.photographer
        order = form.save()
        self.assertEqual(order.order_line.qty_delivered_method, "pan_rental")
        order.action_confirm()
        with Form(order) as form:
            with form.order_line.edit(0) as line:
                line.product_uom_qty = 2
        self.assertEqual(order.order_line.task_id.allocated_hours, 0)

    def test_who_does_the_billing_opens_an_order(self):
        """Also with Project installed, and without seeing a project they may not see."""
        order = self.make_mixed()
        billing = self.salesman("rental-hours", "account.group_account_invoice")
        self.env.flush_all()
        self.env.invalidate_all()
        with Form(order.with_user(billing)) as form:
            self.assertEqual(form.partner_id, self.partner)

    def test_two_rooms_are_not_two_hours(self):
        """Whatever is filled in first."""
        hour = self.env.ref("uom.product_uom_hour")
        unit = self.env.ref("uom.product_uom_unit")
        self.env.user.group_ids |= self.env.ref("uom.group_uom")
        steps = {
            "type": "service",
            "service_policy": "ordered_prepaid",
            "pan_rent_ok": True,
        }
        for model in ("product.template", "product.product"):
            for names in (
                ("type", "service_policy", "pan_rent_ok"),
                ("pan_rent_ok", "type", "service_policy"),
            ):
                form = Form(self.env[model])
                form.name = "Room"
                for name in names:
                    form[name] = steps[name]
                    if name == "service_policy" and not form.pan_rent_ok:
                        self.assertEqual(form.uom_id, hour)
                self.assertEqual(form.uom_id, unit)
                self.assertEqual(form.save().uom_id, unit)
