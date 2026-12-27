# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _compute_project_ids(self):
        """Odoo looks for the projects by a field that only salespeople may read, so who only does the billing could not
        open any order. They see the projects they may see."""
        if self.env.su or self.env.user.has_group("sales_team.group_sale_salesman"):
            return super()._compute_project_ids()
        super(SaleOrder, self.sudo())._compute_project_ids()
        for order in self:
            projects = order.sudo().project_ids.with_env(self.env)
            projects = projects._filtered_access("read")
            order.project_ids = projects
            order.project_count = len(projects.filtered("active"))
        return None

    def write(self, vals):
        """A task that is due at the return moves along with it. A date somebody chose stays."""
        tasks = {}
        if "pan_rental_stop" in vals:
            tasks = {
                order: order.sudo().order_line.task_id.filtered(
                    lambda task, stop=order.pan_rental_stop: (
                        stop and task.date_deadline == stop
                    )
                )
                for order in self.filtered("pan_is_rental")
            }
        result = super().write(vals)
        for order, due in tasks.items():
            due.date_deadline = order.pan_rental_stop
        return result


class SaleOrderLine(models.Model):
    """What is rented has a price for its period, whatever the hours somebody worked on it."""

    _inherit = "sale.order.line"

    def _recompute_qty_to_invoice(self, start_date, end_date):
        lines = self.filtered(lambda line: not line.pan_is_rental)
        return super(SaleOrderLine, lines)._recompute_qty_to_invoice(
            start_date, end_date
        )

    def _convert_qty_company_hours(self, dest_company):
        """One photographer for a day is one piece, not one hour of work."""
        if self.pan_is_rental:
            return 0.0
        return super()._convert_qty_company_hours(dest_company)

    def _timesheet_create_project(self):
        project = super()._timesheet_create_project()
        template = self.product_id.project_template_id
        lines = self.order_id.order_line.filtered(
            lambda line: (
                line.product_id.service_tracking in ("task_in_project", "project_only")
                and line.product_id.project_template_id == template
            )
        )
        if not template.allocated_hours and any(lines.mapped("pan_is_rental")):
            project.allocated_hours = sum(
                line._convert_qty_company_hours(self.company_id) for line in lines
            )
        return project

    def _timesheet_create_task(self, project):
        """The work on a rental is due at its end, unless the template of the task knows better."""
        task = super()._timesheet_create_task(project)
        if self.order_id.pan_is_rental and not task.date_deadline:
            task.date_deadline = self.order_id.pan_rental_stop
        return task
