# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""What the resources of a role do in a period: other rentals, shifts, time off."""

from collections import defaultdict
from datetime import timedelta

from odoo.addons.pan_planning.availability import (
    BUSY,
    FLEXIBLE,
    OUTSIDE,
    OVER,
)
from odoo.addons.pan_planning.tools import aware, naive
from odoo.addons.pan_rental.tools import Use, most_at_once
from odoo.tools.intervals import Intervals

# What a planner may decide against: who was chosen by hand stays, also at these.
BY_CHOICE = {FLEXIBLE, OUTSIDE, OVER}


def is_material(resource):
    return resource.resource_type != "user"


def overlap(use, start, stop):
    return use.start < stop and use.stop > start


class Away(list):
    """The uses of one product, as every product of a rental has them, and with them what it takes to say who is free.

    :param rentals: the uses that are of rentals, with the id of the resource when it is known
    :param shifts: ``{order: shifts}`` of these rentals
    """

    def __init__(self, product, availability, company, rentals, shifts, others):
        self.availability = availability
        self.shifts = shifts
        # Also those that are removed on the way: the availability was read with them.
        self.own_ids = {order: own.ids for order, own in shifts.items()}
        self.rest = timedelta(hours=product.pan_preparation_hours)
        self.role = role = product.pan_planning_role_id
        self.resources = availability.with_role(role, company)
        self.taken, self.loose = defaultdict(list), []
        for use, its_role in rentals:
            for id_ in use.lots:
                self.taken[id_].append(use)
            if not use.lots and its_role == role:
                self.loose.append(use)
        super().__init__(self.loose)
        for resource in self.resources:
            self.extend(self._get_uses(resource, others[resource.id]))

    def _get_uses(self, resource, others):
        """One after the other, never two at once: what is taken twice is still one."""
        closed = [
            use._replace(stop=use.stop - self.rest)
            for use in [*others, *self._get_closed(resource)]
            # Whoever draws a calendar adds the preparation again, and that is only for a rental.
            if use.stop - self.rest > use.start
        ]
        covered = Intervals()
        for use in [*self.taken[resource.id], *closed]:
            mine = Intervals([(aware(use.start), aware(use.stop), resource)])
            for start, stop, __ in mine - covered:
                yield use._replace(start=naive(start), stop=naive(stop))
            covered |= mine

    def _get_closed(self, resource):
        availability, id_ = self.availability, resource.id
        nobody = resource.env["sale.order"]
        leaves = availability.leaves[id_]
        if is_material(resource):
            leaves = [
                leave for leave in leaves if leave not in availability.closed[id_]
            ]
        for start, stop, __ in leaves:
            yield Use(start, stop, 1, nobody, (id_,))
        whole = [(aware(availability.start), aware(availability.stop), resource)]
        if is_material(resource):
            # Its working hours are those at which it is used by our own people.
            closed = []
        elif id_ in availability.flexible:
            closed = whole
        else:
            work = availability.work[id_] | availability.breaks[id_]
            closed = Intervals(whole) - work
        for start, stop, __ in closed:
            yield Use(naive(start), naive(stop), 1, nobody, (id_,))

    # ------------------------------------------------------------------------------------------------- who is free

    def get_own(self, order):
        """The shifts of the order that is asking."""
        asking = order._origin if order else None
        return self.shifts.get(asking) or self.availability.shifts

    def drop_own(self, order, gone):
        """These are about to be removed, so who had them can have one again."""
        self.shifts[order._origin] = self.get_own(order) - gone

    def get_refusals(self, resource, start, stop, order):
        asking = order._origin if order else None
        found = self.availability.get_refusals(
            resource, start, stop, exact=True, without=self.own_ids.get(asking, ())
        )
        if any(
            overlap(use, start - self.rest, stop)
            for use in self.taken[resource.id]
            if not asking or use.order != asking
        ):
            found = found | {BUSY}
        return found

    def get_free(self, start, stop, order, gone=None):
        """Who has the role and can have it, without who has it already.

        :param gone: shifts of the order that do not go on
        """
        own = self.get_own(order)
        own = (own - gone if gone else own).resource_id
        return (self.resources - own).filtered(
            lambda resource: not self.get_refusals(resource, start, stop, order)
        )

    def is_kept(self, track, start, stop, order):
        """Whether who has these shifts, of one piece, keeps them when the rental is from ``start`` to ``stop``."""
        for shift, begin, end in track._pan_get_taken(start, stop, moved=True):
            resource = shift.resource_id
            if not resource:
                continue
            refusals = self.get_refusals(resource, begin, end, order)
            if refusals and refusals <= BY_CHOICE:
                refusals -= self.get_refusals(resource, shift.start, shift.stop, order)
            if refusals:
                return False
        return True

    def _get_own_tracks(self, order):
        """Per piece of this role that the order has. A photographer on the same order is no room."""
        own = self.get_own(order).filtered(
            lambda shift: (
                shift.sale_line_id.product_id.pan_planning_role_id == self.role
            )
        )
        return [
            track
            for shifts in own.grouped("sale_line_id").values()
            for track in shifts._pan_get_tracks()
            if track.resource_id
        ]

    def count_free(self, start, stop, order):
        own = self._get_own_tracks(order)
        kept, seen, gone = 0, set(), self.availability.shifts
        for track in own:
            ids = set(track.resource_id.ids)
            if not self.is_kept(track, start, stop, order):
                gone |= track
            elif not ids <= seen:
                kept += 1
                seen |= ids
        asking = order._origin if order else None
        loose = [use[:3] for use in self.loose if not asking or use.order != asking]
        free = (
            kept
            + len(self.get_free(start, stop, order, gone))
            - most_at_once(loose, start - self.rest, stop)
        )
        if gone and order._pan_is_started():
            # Who is in a room does not go to another one because the rental takes longer.
            free = min(free, kept)
        return free
