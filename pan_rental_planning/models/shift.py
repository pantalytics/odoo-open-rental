# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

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

    def _pan_get_tracks(self):
        """The shifts of one line, per piece that is rented. What a planner put before or after a shift of the rental is
        the rest of it: two people who divide the day are one photographer, two rooms one after the other one room."""
        tracks = [shift for shift in self.sorted("id") if shift.pan_rental_start]
        for part in self.filtered(lambda s: not s.pan_rental_start).sorted("start"):
            length = part.stop - part.start
            for index, track in enumerate(tracks):
                together = sum(
                    (
                        max(
                            min(part.stop, shift.stop) - max(part.start, shift.start),
                            timedelta(),
                        )
                        for shift in track
                    ),
                    timedelta(),
                )
                # A few minutes to take over are not somebody extra.
                if together * 2 < length:
                    tracks[index] = track | part
                    break
            else:
                tracks.append(part)
        return tracks

    def _pan_get_was(self):
        """The period of the rental when these shifts were made or last moved, or None."""
        shifts = self.filtered("pan_rental_start") or (
            self.sale_line_id.pan_shift_ids.filtered("pan_rental_start")
        )
        return (
            shifts and (shifts[0].pan_rental_start, shifts[0].pan_rental_stop) or None
        )

    def _pan_get_moved(self, start, stop):
        """``[(shift, start, stop)]``: these shifts, of one piece, when their rental is from ``start`` to ``stop``. An end
        that is that of the rental follows it. One a planner chose stays, and moves along when the rental starts at
        another moment. A part for which no time is left is not in it."""
        was = self._pan_get_was() or (start, stop)
        moved, rows = start - was[0], []
        for shift in self.sorted("start"):
            begin = start if shift.start == was[0] else shift.start + moved
            end = stop if shift.stop == was[1] else shift.stop + moved
            if shift.start >= was[0]:
                begin = max(begin, start)
            if shift.stop <= was[1]:
                end = min(end, stop)
            was_in = shift.start < was[1] and shift.stop > was[0]
            if end > begin and (not was_in or (begin < stop and end > start)):
                rows.append((shift, begin, end))
        return rows or [(self.sorted("start")[:1], start, stop)]

    def _pan_get_taken(self, start, stop, moved=False):
        """``[(shift, start, stop)]``: when somebody is gone for these shifts, of one piece. The customer has the room for
        the whole period, whatever a planner does with the shift; a person is where the shift says."""
        rows = (
            self._pan_get_moved(start, stop)
            if moved
            else [(shift, shift.start, shift.stop) for shift in self.sorted("start")]
        )
        for index, (shift, begin, end) in enumerate(rows):
            if shift.resource_id and is_material(shift.resource_id):
                if not index:
                    begin = min(begin, start)
                following = rows[index + 1][1] if index + 1 < len(rows) else stop
                end = max(end, following)
            yield shift, begin, end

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
        """Writes the times of these shifts, of one piece, that go with a new period of the rental."""
        rows = self._pan_get_moved(start, stop)
        # Of what a planner made is only the period written when nothing else has it.
        made = self.filtered("pan_rental_start") or rows[0][0]
        for shift, begin, end in rows:
            values = {"start": begin, "stop": end}
            if shift in made:
                values.update(pan_rental_start=start, pan_rental_stop=stop)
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
                # A planner may not read orders.
                | Domain("sale_line_id", "any!", [("pan_is_rental", "=", False)])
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
