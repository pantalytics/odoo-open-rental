# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.addons.pan_planning.availability import Availability, get_resources
from odoo.addons.pan_rental.tools import Use
from odoo.exceptions import UserError
from odoo.fields import Domain

from ..away import Away


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.depends(
        "type", "pan_is_planned", "pan_planning_role_id.resource_ids", "pan_rent_ok"
    )
    def _compute_pan_rental_pieces(self):
        super()._compute_pan_rental_pieces()
        planned = self.product_variant_ids._pan_filter_planned()
        pieces = planned._pan_get_pieces(self.env.company)
        for product in planned:
            product.product_tmpl_id.pan_rental_pieces = pieces[product]

    def _pan_filter_planned(self):
        return self.filtered(
            lambda template: (
                template.type == "service"
                and template.pan_rent_ok
                and template.pan_is_planned
                and template.sudo().pan_planning_role_id
            )
        )

    def write(self, vals):
        if not {"type", "pan_rent_ok", "pan_is_planned", "pan_planning_role_id"} & (
            vals.keys()
        ):
            return super().write(vals)
        before = self._pan_filter_planned()
        result = super().write(vals)
        planned = self._pan_filter_planned()
        if rented := (before - planned)._pan_get_rented_lines():
            # The rooms would be let go of and not counted any more, with the guests still to come.
            raise UserError(
                self.env._(
                    "%s has confirmed rentals that are not over. Until then it keeps Rental, Plan Shifts and a role.",
                    ", ".join(rented.product_id.product_tmpl_id.mapped("name")),
                )
            )
        (planned - before)._pan_plan_rented()
        return result

    def _pan_get_rented_lines(self):
        """What was confirmed of these products, in any company, and is not over."""
        return (
            self.env["sale.order.line"]
            .sudo()
            .search(
                [
                    ("product_id.product_tmpl_id", "in", self.ids),
                    ("pan_is_rental", "=", True),
                    ("state", "=", "sale"),
                    ("pan_rental_stop", ">", fields.Datetime.now()),
                ]
            )
            .filtered(lambda line: line._pan_get_units() and not line._pan_is_back())
        )

    def _pan_plan_rented(self):
        """Rentals that are running or still to come get their shifts now. What does not fit becomes an open shift."""
        self._pan_get_rented_lines().order_id._pan_take(refuse=False)


class ProductProduct(models.Model):
    """A room or a photographer: there are as many as have the role in Planning, and they are free when they are free
    there."""

    _inherit = "product.product"

    @api.model
    def _pan_get_planned_domain(self):
        return Domain(
            [
                ("type", "=", "service"),
                ("pan_rent_ok", "=", True),
                ("pan_is_planned", "=", True),
                ("pan_planning_role_id", "!=", False),
            ]
        )

    def _pan_filter_planned(self):
        return self.filtered(
            lambda product: product.product_tmpl_id._pan_filter_planned()
        )

    def _pan_get_pieces(self, company, warehouse=False):
        planned = self._pan_filter_planned()
        pieces = super(ProductProduct, self - planned)._pan_get_pieces(
            company, warehouse
        )
        if planned:
            resources = get_resources(
                self.env, planned.sudo().pan_planning_role_id, company
            )
            for product in planned:
                role = product.sudo().pan_planning_role_id
                pieces[product] = float(
                    len(resources.filtered(lambda r, role=role: role in r.pan_role_ids))
                )
        return pieces

    def _pan_may_set_pieces(self):
        if self._pan_filter_planned():
            return self.env["pan.planning.role"].has_access("write")
        return super()._pan_may_set_pieces()

    def _pan_action_set_pieces(self):
        if not self._pan_filter_planned():
            return super()._pan_action_set_pieces()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Planning Role"),
            "res_model": "pan.planning.role",
            "res_id": self.pan_planning_role_id.id,
            "views": [(False, "form")],
            "target": "new",
        }

    def _pan_get_away(self, start, stop, company, warehouse=False):
        planned = self._pan_filter_planned()
        away = super(ProductProduct, self - planned)._pan_get_away(
            start, stop, company, warehouse
        )
        if planned:
            away.update(planned._pan_get_planned_away(start, stop, company))
        return away

    def _pan_get_planned_away(self, start, stop, company):
        """As ``_pan_get_away``, for rooms and people: ``{product: Away}``."""
        planned = self.sudo()
        roles = planned.pan_planning_role_id
        resources = get_resources(self.env, roles, company)
        now = fields.Datetime.now()
        lines = self.env["sale.order.line"].sudo()
        # A room can have more roles: then another product takes it too, with a preparation time of its own.
        rest = max(
            planned.search(self._pan_get_planned_domain()).mapped(
                "pan_preparation_hours"
            ),
            default=0,
        )
        lines = lines.search(
            self._pan_get_away_domain(company)
            & Domain("product_id", "any", self._pan_get_planned_domain())
            & (
                Domain("product_id.pan_planning_role_id", "in", roles.ids)
                | Domain("pan_resource_ids", "in", resources.ids)
            )
            & (
                Domain("pan_qty_out", ">", 0)
                | Domain("pan_rental_start", "<", stop + timedelta(hours=rest))
                & Domain("pan_rental_stop", ">", start)
            )
        ).filtered(lambda line: line._pan_get_kept() > 0)
        rentals, shifts = [], defaultdict(self.env["pan.planning.shift"].sudo().browse)
        for line in lines:
            shifts[line.order_id] |= line.pan_shift_ids
            role = line.product_id.pan_planning_role_id
            rentals += ((use, role) for use in line._pan_get_planned_uses(now))
        of_rentals = lines.pan_shift_ids
        availability = Availability(resources | of_rentals.resource_id, start, stop)
        others = defaultdict(list)
        for shift in availability.shifts.search(
            [
                ("resource_id", "in", resources.ids),
                ("start", "<", stop),
                ("stop", ">", start),
                ("allocated_percentage", ">", 0),
                ("id", "not in", of_rentals.ids),
            ]
        ):
            others[shift.resource_id.id].append(
                Use(
                    shift.start,
                    shift.stop,
                    1,
                    shift.sale_order_id,
                    (shift.resource_id.id,),
                )
            )
        return {
            product: Away(
                product.sudo(), availability, company, rentals, shifts, others
            )
            for product in self
        }

    def _pan_count_free(self, pieces, away, start, stop, order=None):
        if not isinstance(away, Away):
            return super()._pan_count_free(pieces, away, start, stop, order)
        return float(away.count_free(start, stop, order))

    def _pan_get_overbooked(self, company, warehouse=False):
        """Time off and other shifts make a rental short as well, so all of these are looked at."""
        planned = self._pan_filter_planned()
        return planned | super(ProductProduct, self - planned)._pan_get_overbooked(
            company, warehouse
        )
