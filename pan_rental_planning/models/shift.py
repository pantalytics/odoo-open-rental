# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.fields import Domain

from ..away import is_material


class PlanningShift(models.Model):
    """The shift of a rental. A planner can give it to somebody else or to other hours; the rental keeps its period."""

    _inherit = "pan.planning.shift"

    pan_rental_start = fields.Datetime(
        "Rented From",
        copy=False,
        readonly=True,
        help="The period of the rental this shift was made for, to know what a planner changed since.",
    )
    pan_rental_stop = fields.Datetime("Rented To", copy=False, readonly=True)

    def _pan_get_moved(self, start, stop):
        """The times of this shift when its rental is from ``start`` to ``stop``. An end that is that of the rental
        follows it. One a planner chose stays, and moves along when the rental starts at another moment."""
        self.ensure_one()
        was = self.pan_rental_start or start, self.pan_rental_stop or stop
        moved = start - was[0]
        begin = start if self.start == was[0] else self.start + moved
        end = stop if self.stop == was[1] else self.stop + moved
        return (begin, end) if end > begin else (start, stop)

    def _pan_filter_told(self):
        """Shifts that are still to come and that somebody got a mail about, or saw in their schedule."""
        now = fields.Datetime.now()
        return self.filtered(
            lambda shift: (
                shift.resource_id
                and not is_material(shift.resource_id)
                and shift.state == "published"
                and not shift.to_resend
                and shift.stop > now
            )
        )

    def _pan_follow(self, start, stop):
        """Writes the times that go with a new period of the rental."""
        for shift in self:
            begin, end = shift._pan_get_moved(start, stop)
            values = {
                "start": begin,
                "stop": end,
                "pan_rental_start": start,
                "pan_rental_stop": stop,
            }
            values = {
                name: value for name, value in values.items() if shift[name] != value
            }
            if values and is_material(shift.resource_id) and shift.resource_id:
                # There is nobody to tell.
                values["to_resend"] = False
            if values:
                shift._write_shifts(values)

    # ------------------------------------------------------------------------------------- a copy is not a rental

    @api.model
    def _copy_week(self, first_day, domain=(), weeks=1):
        """Next week the room is rented by somebody else, or by nobody."""
        return super()._copy_week(
            first_day,
            Domain(domain or Domain.TRUE)
            & (
                Domain("sale_line_id", "=", False)
                | Domain("sale_line_id.pan_is_rental", "=", False)
            ),
            weeks,
        )

    def _get_copied_values(self):
        values = super()._get_copied_values()
        if self.sudo().sale_line_id.pan_is_rental:
            values["sale_line_id"] = False
        return values

    def copy_data(self, default=None):
        vals_list = super().copy_data(default)
        for shift, vals in zip(self.sudo(), vals_list, strict=True):
            if shift.sale_line_id.pan_is_rental and "sale_line_id" not in (
                default or {}
            ):
                vals["sale_line_id"] = False
        return vals_list
