# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.addons.pan_planning.availability import get_resources
from odoo.addons.pan_planning.tools import PLANNER
from odoo.exceptions import UserError
from odoo.tools import plaintext2html

from ..away import is_material


class SaleOrder(models.Model):
    """Every room and everybody on a confirmed rental has a shift for its period, and the shift follows the order."""

    _inherit = "sale.order"

    pan_shift_count = fields.Char("Planned", compute="_compute_pan_shift_count")
    pan_is_unplanned = fields.Boolean(compute="_compute_pan_shift_count")
    pan_has_resources = fields.Boolean(compute="_compute_pan_has_resources")

    @api.depends("order_line.pan_resource_ids")
    def _compute_pan_has_resources(self):
        for order in self:
            order.pan_has_resources = bool(order.sudo().order_line.pan_resource_ids)

    def _compute_pan_shift_count(self):
        for order in self:
            lines = order.sudo()._pan_get_planned_lines()
            asked = sum(line._pan_get_units() for line in lines)
            planned = sum(
                all(shift.resource_id for shift in track)
                for line in lines
                for track in line.pan_shift_ids._pan_get_tracks()
            )
            order.pan_shift_count = f"{planned} / {asked}" if asked else False
            order.pan_is_unplanned = planned < asked

    def _pan_get_planned_lines(self):
        return self._pan_get_rental_lines()._pan_filter_planned()

    def _pan_is_started(self):
        self.ensure_one()
        order = self._origin
        return order.state == "sale" and (
            order.pan_rental_start <= fields.Datetime.now()
            or any(line._pan_get_picked() > 0 for line in order._pan_get_rental_lines())
        )

    # -------------------------------------------------------------------------------------------------- free

    def _pan_get_free(self):
        """Two products with one role, as a room with and without breakfast, take of the same rooms."""
        result = super()._pan_get_free()
        for order, free in result.items():
            planned = order._pan_get_planned_lines().product_id
            for role, products in (
                planned.sudo().grouped("pan_planning_role_id").items()
            ):
                if role and len(products) > 1:
                    needs = {
                        product._origin.id: need
                        for product, need in order._pan_get_needs().items()
                        if product in products
                    }
                    total = sum(needs.values())
                    for product in free:
                        if product in products._origin:
                            free[product] -= total - needs.get(product.id, 0.0)
        return result

    def _pan_take(self, promised=None, refuse=True):
        lines = self._pan_get_planned_lines()
        if not lines:
            return super()._pan_take(promised, refuse)
        # Products that share a room each have a guard of their own, and Auto Plan takes rooms too.
        lines._pan_lock_resources()
        may_be_left = self
        if refuse and not self._pan_may_be_short():
            may_be_left = self.filtered(
                lambda order: all(
                    order._pan_was_promised(promised or {}, product, need)
                    for product, need in order._pan_get_needs().items()
                )
            )
        return super(
            SaleOrder, self.with_context(pan_may_be_left=may_be_left.ids)
        )._pan_take(promised, refuse)

    def _pan_choose_pieces(self, *args, **kwargs):
        result = super()._pan_choose_pieces(*args, **kwargs)
        for order in self.filtered(lambda order: order.state == "sale"):
            order._pan_plan_shifts()
        return result

    def _pan_hand_over(self, kind, items, date=None, charge_late=True):
        lines = self._pan_get_planned_lines()
        lines._pan_lock_resources()
        handovers = super()._pan_hand_over(kind, items, date, charge_late)
        if lines:
            self._pan_plan_shifts()
        return handovers

    def write(self, vals):
        result = super().write(vals)
        if vals.get("state") in ("draft", "sent", "cancel"):
            self.filtered("pan_is_rental")._pan_get_rental_lines()._pan_release_shifts()
        return result

    def _pan_offer_undo(self, before):
        """Not when a part of a divided shift went: Undo does not bring that back."""
        had = sum(len(values["shifts"]) for __, values in before["lines"])
        offer = super()._pan_offer_undo(before)
        return len(self.sudo().order_line.pan_shift_ids) >= had and offer

    # ------------------------------------------------------------------------------------------------ shifts

    def _pan_plan_shifts(self):
        """A shift per piece, for the period of the order. What is right already stays as it is."""
        self.ensure_one()
        lines = self._pan_get_planned_lines().sudo()
        if not lines:
            return
        shifts = lines.pan_shift_ids
        told = shifts._pan_filter_told()
        names = {shift.id: shift.resource_id.name for shift in told}
        periods = {line: line._pan_get_shift_period() for line in lines}
        aways = lines.product_id._pan_get_away(
            min(start for start, __ in periods.values()),
            max(stop for __, stop in periods.values()),
            self.company_id,
        )
        broken = []
        # What stays first, so that nobody else on this order gets it.
        for line, (start, stop) in periods.items():
            gone, divided = self._pan_get_surplus(line, start, stop, aways)
            broken += divided.resource_id.mapped("name")
            aways[line.product_id].drop_own(self, gone)
            for track in (line.pan_shift_ids - gone)._pan_get_tracks():
                track._pan_follow(start, stop)
            gone.unlink()
        for line, (start, stop) in periods.items():
            missing = line._pan_get_units() - len(line.pan_shift_ids._pan_get_tracks())
            if missing > 0 and not line._pan_is_back():
                free = aways[line.product_id].get_free(start, stop, self)
                self._pan_plan_line(line, start, stop, free)
        changed = [
            name
            for id_, name in names.items()
            if not (shift := shifts.browse(id_).exists()) or shift.to_resend
        ]
        self._pan_tell_changed(changed)
        self._pan_tell_changed(broken, divided=True)

    def _pan_get_surplus(self, line, start, stop, aways):
        """The shifts that do not go on with a line in this period, and of these the ones a planner had divided."""
        now = fields.Datetime.now()
        none = line.pan_shift_ids.browse()
        gone, divided = none, none
        if line._pan_is_back():
            return gone, divided
        units, made = line._pan_get_units(), 0
        tracks = line.pan_shift_ids._pan_get_tracks()
        for track in sorted(
            tracks, key=lambda track: (not track.resource_id, track[0].id)
        ):
            if len(track) == 1 and not track.resource_id:
                gone |= track
                continue
            # What a planner added counts, and is only taken away when nothing is rented.
            made += any(shift.pan_rental_start for shift in track)
            if not units or made > units:
                gone |= track.filtered(lambda shift: shift.stop > now)
                continue
            was = track._pan_get_was()
            is_less = was and was[0] <= start and stop <= was[1]
            if (
                is_less
                or self._pan_is_started()
                or aways[line.product_id].is_kept(track, start, stop, self)
            ):
                kept = none.union(
                    *(row[0] for row in track._pan_get_moved(start, stop))
                )
                left = track - kept
            else:
                left = track
            gone |= left
            if left and len(track) > 1:
                divided |= track
        return gone, divided

    def _pan_plan_line(self, line, start, stop, free):
        """Auto Plan for exactly this period. A room is planned at once; people hear of it when the planner publishes."""
        units = line._pan_get_units()
        result = line._pan_auto_plan(start, stop, units=units, among={line: free})
        made = result["shifts"]
        left, __ = result["left"].get(line, (0, None))
        if left:
            allowed = self.env.context.get("pan_may_be_left")
            if allowed is not None and self.id not in allowed:
                raise UserError(
                    "\n".join(
                        [
                            self.env._("Not enough free."),
                            self._pan_format_shortage(
                                line.product_id.sudo(False), units, units - left
                            ),
                        ]
                    )
                )
            nobody = line.pan_resource_ids.browse()
            made |= line._pan_make_shifts([(line, nobody, start, stop)] * int(left))
        made._write_shifts({"pan_rental_start": start, "pan_rental_stop": stop})
        made.filtered(
            lambda shift: shift.resource_id and is_material(shift.resource_id)
        )._write_shifts({"state": "published", "to_resend": False})

    def _pan_tell_changed(self, names, divided=False):
        """People who were told about a shift hear of the change when a planner publishes: say so to the planners. And
        what they divided over more people, and does not fit any more, is theirs to look at."""
        if not names:
            return
        planners = self.env.ref(PLANNER).sudo().all_user_ids
        for user in planners.filtered(
            lambda user: user.active and self.company_id in user.company_ids
        ):
            if user == self.env.user:
                continue
            env = self.with_context(lang=user.lang).env
            values = {"order": self.name, "names": ", ".join(sorted(set(names)))}
            text = (
                env._("%(order)s changed. Check the shifts of %(names)s.", **values)
                if divided
                else env._(
                    "%(order)s changed. Publish the schedule to tell %(names)s.",
                    **values,
                )
            )
            self.env["mail.thread"].sudo().with_context(lang=user.lang).message_notify(
                subject=text,
                body=plaintext2html(text),
                partner_ids=user.partner_id.ids,
                force_send=False,
            )

    def action_pan_rental_shifts(self):
        """The schedule on the days of the rental, with everybody who has the role."""
        self.ensure_one()
        self.check_access("read")
        lines = self._pan_get_planned_lines()
        roles = lines.product_id.sudo().pan_planning_role_id
        resources = (
            get_resources(self.env, roles, self.company_id) | lines.pan_resource_ids
        )
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_planning.action_shift_planner"
        )
        return {
            **action,
            # Open shifts too: that is what nobody could be found for.
            "domain": [("resource_id", "in", [*resources.ids, False])],
            "context": {"initial_date": str(self.pan_rental_start)},
        }
