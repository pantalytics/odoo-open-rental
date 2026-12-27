# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta
from math import ceil

from odoo import api, fields, models
from odoo.addons.pan_planning.availability import get_resources
from odoo.addons.pan_planning.tools import take_turns
from odoo.addons.pan_rental.models.product_product import LATE_AWAY
from odoo.addons.pan_rental.tools import Use

from ..away import is_material


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    pan_shift_ids = fields.One2many(
        "pan.planning.shift",
        "sale_line_id",
        "Shifts",
        groups="pan_planning.group_planner",
    )
    pan_resource_ids = fields.Many2many(
        "resource.resource",
        "pan_rental_line_resource_rel",
        "line_id",
        "resource_id",
        string="Resources",
        compute="_compute_pan_resource_ids",
        store=True,
        copy=False,
        help="Which room or who. A planner can change it in Planning.",
    )

    @api.depends("pan_is_rental", "pan_shift_ids.resource_id")
    def _compute_pan_resource_ids(self):
        for line in self:
            line.pan_resource_ids = (
                line.sudo().pan_shift_ids.resource_id if line.pan_is_rental else False
            )

    def _pan_filter_planned(self):
        planned = self.product_id._pan_filter_planned()
        return self.filtered(
            lambda line: line.pan_is_rental and line.product_id in planned
        )

    def _pan_lock_resources(self):
        """One transaction at a time decides about these rooms and people."""
        if self:
            roles = self.product_id.sudo().pan_planning_role_id
            resources = get_resources(self.env, roles, self.company_id)
            take_turns((resources | self.sudo().pan_shift_ids.resource_id).sorted("id"))

    def _get_pan_sold_hours(self):
        """What is rented has a period, not a number of hours to plan somewhere."""
        return 0.0 if self.pan_is_rental else super()._get_pan_sold_hours()

    def _pan_get_units(self):
        """Whatever the unit is, a rental has as many as were ordered."""
        if not self.pan_is_rental:
            return super()._pan_get_units()
        return ceil(round(self._pan_in_product_unit(self.product_uom_qty), 2))

    def _pan_is_back(self):
        """Everything came back. A line of which the number is 0 never had anything."""
        self.ensure_one()
        return (
            self.pan_qty_returned + self.pan_qty_lost > 0 and self._pan_get_kept() <= 0
        )

    def _pan_get_planned_tracks(self):
        """The shifts per room or person that is known, or that a planner divided."""
        return [
            track
            for track in self.pan_shift_ids._pan_get_tracks()
            if len(track) > 1 or track.resource_id
        ]

    def _pan_get_shift_period(self):
        """From when until when the customer has it: the period of the order, or what was picked up sooner and is all
        back sooner. While a part is still away nobody knows which one came back."""
        self.ensure_one()
        start, stop = self.pan_rental_start, self.pan_rental_stop
        done = self.pan_handover_ids.filtered(lambda handover: not handover.undone)
        start = min(
            [start, *done.filtered(lambda h: h.kind == "pickup").mapped("date")]
        )
        if self._pan_is_back():
            last = max(done.filtered(lambda h: h.kind != "pickup").mapped("date"))
            # A shift is at least a minute.
            stop = min(stop, max(last, start + timedelta(minutes=1)))
        return start, stop

    def _pan_get_planned_uses(self, now):
        """What this line takes: one per resource that is known, and one for those that are not."""
        self.ensure_one()
        start, stop = self._pan_get_shift_period()
        if self.pan_qty_out > 0 and stop < now:
            stop = now + LATE_AWAY
        rest = timedelta(hours=self.product_id.pan_preparation_hours)
        tracks = self._pan_get_planned_tracks()
        for track in tracks:
            for shift, begin, end in track._pan_get_taken(start, stop):
                ids = tuple(shift.resource_id.ids)
                yield Use(begin - rest, end, 1, self.order_id, ids)
        left = self._pan_get_units() - len(tracks)
        if left > 0:
            yield Use(start - rest, stop, left, self.order_id)

    def write(self, vals):
        if {"product_id", "pan_is_rental"} & vals.keys():
            # The room of another product, or of what is sold from now on.
            self.filtered(
                lambda line: (
                    line.pan_is_rental
                    and (
                        vals.get("product_id", line.product_id.id) != line.product_id.id
                        or not vals.get("pan_is_rental", True)
                    )
                )
            )._pan_release_shifts()
        return super().write(vals)

    def _pan_get_undo_values(self):
        """Who has which hours, and heard of it: the screen of a rental shows who, a planner the rest."""
        shifts = self.sudo().pan_shift_ids
        return {
            **super()._pan_get_undo_values(),
            "shifts": sorted(
                [shift.resource_id.id or 0, str(shift.start), str(shift.stop)]
                for shift in shifts
            ),
        }

    def _pan_put_back(self, values):
        """The same rooms and people, when they are still free."""
        super()._pan_put_back(values)
        line = self.sudo()
        had = line.pan_resource_ids.browse(
            {row[0] for row in values.get("shifts", ()) if row[0]}
        )
        missing = had - line.pan_shift_ids.resource_id
        if not missing:
            return
        start, stop = line._pan_get_shift_period()
        away = line.product_id._pan_get_away(start, stop, line.company_id)[
            line.product_id
        ]
        free = missing & away.get_free(start, stop, line.order_id)
        for shift in line.pan_shift_ids:
            if free and shift.resource_id not in had:
                values = {"resource_id": free[0].id}
                if is_material(free[0]):
                    # There is nobody to tell.
                    values["to_resend"] = False
                shift._write_shifts(values)
                free -= free[0]

    def _pan_release_shifts(self):
        """These rooms and people are free again. What is over stays: that was worked."""
        now = fields.Datetime.now()
        lines = self.sudo()
        for order, mine in lines.grouped("order_id").items():
            shifts = mine.pan_shift_ids.filtered(lambda shift: shift.stop > now)
            names = shifts._pan_filter_told().resource_id.mapped("name")
            shifts.unlink()
            order._pan_tell_changed(names)

    # ------------------------------------------------------------------------------------------ on a timeline

    @api.model
    def _pan_get_schedule_rows(self, field_name):
        if field_name != "pan_resource_ids":
            return super()._pan_get_schedule_rows(field_name)
        products = self.env["product.product"]
        roles = products.search(products._pan_get_planned_domain()).pan_planning_role_id
        return self.env["resource.resource"].search(
            [
                ("pan_role_ids", "in", roles.ids),
                ("company_id", "in", [*self.env.companies.ids, False]),
            ],
            limit=1000,
        )

    @api.model
    def _pan_get_schedule_notes(self, rows):
        if rows._name != "resource.resource":
            return super()._pan_get_schedule_notes(rows)
        return {
            resource.id: ", ".join(resource.pan_role_ids.mapped("name"))
            for resource in rows
            if resource.pan_role_ids
        }
