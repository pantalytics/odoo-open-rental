# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..tools import format_quantity
from .sale_order_deposit import DEPOSIT, REFUND

FREE_FIELDS = {"product_uom_qty", "product_id", "product_uom_id", "pan_is_rental"}


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    pan_is_rental = fields.Boolean(
        string="Rented",
        compute="_compute_pan_is_rental",
        store=True,
        readonly=False,
        precompute=True,
        help="Rented out for the period of the order. Off: sold.",
    )
    pan_rental_start = fields.Datetime(
        related="order_id.pan_rental_start",
        store=True,
        index="btree_not_null",
        readonly=False,
    )
    pan_rental_stop = fields.Datetime(
        related="order_id.pan_rental_stop", store=True, readonly=False
    )
    pan_rental_status = fields.Selection(related="order_id.pan_rental_status")
    qty_delivered_method = fields.Selection(
        selection_add=[("pan_rental", "Pick-ups")],
        ondelete={"pan_rental": "set null"},
    )
    pan_handover_ids = fields.One2many(
        "pan.rental.handover", "order_line_id", string="Pick-ups and Returns"
    )
    pan_qty_returned = fields.Float(
        string="Returned",
        compute="_compute_pan_qty_returned",
        store=True,
        min_display_digits="Product Unit",
    )
    pan_is_overdue = fields.Boolean(string="Late", compute="_compute_pan_is_overdue")
    pan_qty_lost = fields.Float(
        string="Lost",
        compute="_compute_pan_qty_returned",
        store=True,
        min_display_digits="Product Unit",
    )
    pan_qty_out = fields.Float(
        string="Away",
        compute="_compute_pan_qty_returned",
        store=True,
        min_display_digits="Product Unit",
    )

    # The list of a rental has its own column: hidden there, and still shown on a sale.
    pan_qty_invoiced = fields.Float(related="qty_invoiced", string="Pieces Invoiced")

    # ----------------------------------------------------------------------------------------------- compute

    @api.depends("product_id", "order_id.pan_is_rental")
    def _compute_pan_is_rental(self):
        for line in self:
            line.pan_is_rental = (
                line.order_id.pan_is_rental
                and not line.display_type
                and not line.is_downpayment
                and line.product_id.pan_rent_ok
            )

    @api.depends("pan_is_rental")
    def _compute_qty_delivered_method(self):
        super()._compute_qty_delivered_method()

    def _compute_field_value(self, field):
        """What is rented counts by its pick-ups, also a service that Project or Timesheets counts by its hours. Those
        apps may come after this one in the order of overrides, so it is said here, after all of them."""
        super()._compute_field_value(field)
        if field.name == "qty_delivered_method":
            for line in self:
                if line.pan_is_rental:
                    line.qty_delivered_method = "pan_rental"

    @api.depends(
        "product_uom_id",
        "product_uom_qty",
        "pan_has_pickup",
        "order_id.pan_rental_status",
        "pan_handover_ids.quantity",
        "pan_handover_ids.kind",
        "pan_handover_ids.undone",
    )
    def _compute_qty_delivered(self):
        super()._compute_qty_delivered()

    def _prepare_qty_delivered(self):
        quantities = super()._prepare_qty_delivered()
        for line in self:
            if line.qty_delivered_method == "pan_rental":
                quantities[line] = line._pan_get_delivered()
        return quantities

    def _pan_get_delivered(self):
        """What was picked up, or all of it once the rental runs when there is nothing to pick up."""
        self.ensure_one()
        picked = self._pan_in_line_unit(self._pan_sum_handovers("pickup"))
        if self._pan_has_pickup() or picked:
            return picked
        started = self.order_id.pan_rental_status in ("return", "returned")
        return self.product_uom_qty if started else 0.0

    def _pan_sum_handovers(self, kind):
        """In the unit of the product."""
        return sum(
            self.pan_handover_ids.filtered(
                lambda handover: handover.kind == kind and not handover.undone
            ).mapped("quantity")
        )

    @api.depends(
        "product_uom_id",
        "pan_handover_ids.quantity",
        "pan_handover_ids.kind",
        "pan_handover_ids.undone",
    )
    def _compute_pan_qty_returned(self):
        for line in self:
            back = line._pan_sum_handovers("return")
            lost = line._pan_sum_handovers("lost")
            out = line.product_id.uom_id.round(
                line._pan_sum_handovers("pickup") - back - lost
            )
            line.pan_qty_returned = line._pan_in_line_unit(back)
            line.pan_qty_lost = line._pan_in_line_unit(lost)
            line.pan_qty_out = line._pan_in_line_unit(out)

    def _pan_get_waiting(self):
        """How many still have to be picked up, in the unit of the product: that is what goes over the counter, also
        when the order is for a dozen."""
        self.ensure_one()
        return self.product_id.uom_id.round(
            self._pan_in_product_unit(self.product_uom_qty) - self._pan_get_picked()
        )

    def _pan_get_picked(self):
        """How many ever left, also those that are back, in the unit of the product."""
        self.ensure_one()
        return self.product_id.uom_id.round(
            self._pan_in_product_unit(
                self.pan_qty_out + self.pan_qty_returned + self.pan_qty_lost
            )
        )

    @api.depends("pan_qty_out", "pan_rental_stop")
    def _compute_pan_is_overdue(self):
        """The customer still has pieces of it and the return has passed."""
        now = fields.Datetime.now()
        for line in self:
            line.pan_is_overdue = bool(
                line.pan_qty_out > 0
                and line.pan_rental_stop
                and line.pan_rental_stop < now
            )

    def _pan_get_kept(self):
        """How many the customer still has or gets, in the unit of the line."""
        self.ensure_one()
        return max(
            self.product_uom_qty - self.pan_qty_returned - self.pan_qty_lost, 0.0
        )

    def _pan_get_out(self):
        """How many the customer has, in the unit of the product."""
        self.ensure_one()
        return self.product_id.uom_id.round(self._pan_in_product_unit(self.pan_qty_out))

    def _pan_get_open(self, kind):
        """How many there are to pick up or to return."""
        if kind != "pickup":
            return self._pan_get_out()
        return self._pan_get_waiting() if self._pan_has_pickup() else 0.0

    def _pan_get_lots(self, kind):
        """The ids of the pieces that can still be picked up or returned, for goods that are followed one by one."""
        return ()

    def _pan_explain_quantity(self):
        """Why a customer cannot have this many, or an empty text. Other lines may have some of the same product."""
        self.ensure_one()
        order = self.order_id
        if not self.pan_is_rental or not self.product_id:
            return ""
        free = order._pan_get_free()[order].get(self.product_id)
        if free is None:
            return ""
        own = self._pan_in_product_unit(self.product_uom_qty)
        others = order._pan_get_needs().get(self.product_id, 0.0) - own
        return order._pan_explain_free(self.product_id, own, free - max(others, 0.0))

    def _pan_in_product_unit(self, quantity):
        self.ensure_one()
        return self.product_uom_id._compute_quantity(
            quantity, self.product_id.uom_id, round=False
        )

    def _pan_in_line_unit(self, quantity):
        self.ensure_one()
        return self.product_id.uom_id._compute_quantity(
            quantity, self.product_uom_id, round=False
        )

    def action_pan_open_order(self):
        """From a row of what is rented to its order."""
        self.ensure_one()
        self.check_access("read")
        return self.order_id._get_records_action()

    # ------------------------------------------------------------------------------------------ on a timeline

    @api.model
    def _pan_get_schedule_rows(self, field_name):
        """What there is to rent, also when nobody does: the records for the rows of a timeline, or None."""
        product_fields = self.env["product.product"]
        if self._fields[field_name].comodel_name != product_fields._name:
            return None
        return product_fields.search(
            [
                ("pan_rent_ok", "=", True),
                ("company_id", "in", [*self.env.companies.ids, False]),
            ],
            limit=1000,
        )

    @api.model
    def _pan_get_schedule_notes(self, rows):
        """A few words for a row: ``{id: text}``."""
        if rows._name != "product.product":
            return {}
        pieces = rows._pan_get_pieces(self.env.company)
        return {
            product.id: self.env._(
                "%s pieces",
                format_quantity(self.env, product.uom_id.round(pieces[product])),
            )
            for product in rows
            if pieces[product] is not None
        }

    def _pan_has_no_quantity(self):
        """What a customer may add on the quotation is there with 0."""
        self.ensure_one()
        return bool(
            self.product_id
            and self.product_uom_id.compare(self.product_uom_qty, 0) <= 0
            and not self._is_line_optional()
        )

    def _pan_check_quantity(self):
        for line in self.filtered(lambda line: line._pan_has_no_quantity()):
            raise UserError(line._pan_format_no_quantity())

    def _pan_format_no_quantity(self):
        return self.env._(
            "%s: the quantity has to be more than 0.",
            self.product_id.with_context(display_default_code=False).display_name,
        )

    @api.constrains("product_uom_qty", "pan_is_rental")
    def _check_pan_quantity(self):
        for line in self:
            if (
                line.pan_is_rental
                and line.product_uom_id.compare(line.product_uom_qty, 0) < 0
            ):
                raise ValidationError(line._pan_format_no_quantity())

    # -------------------------------------------------------------------------------------------------- crud

    @api.model_create_multi
    def create(self, vals_list):
        promised = (
            self.env["sale.order"]
            .browse({vals["order_id"] for vals in vals_list if vals.get("order_id")})
            ._pan_get_promised()
        )
        lines = super().create(vals_list)
        lines._pan_refuse_counts(vals_list)
        if not self.env.su and set(REFUND) & set(lines.mapped("pan_cost_kind")):
            raise UserError(self.env._("Use Refund Deposit."))
        if any(
            line.pan_cost_of_id and line.pan_cost_of_id.order_id != line.order_id
            for line in lines
        ):
            raise UserError(
                self.env._("The costs and the deposit of a rental stay with it.")
            )
        rentals = lines.filtered("pan_is_rental")
        for line, vals in zip(lines, vals_list):
            if (
                line.pan_is_rental
                and "price_unit" in vals
                and "technical_price_unit" not in vals
            ):
                # Somebody's own price, which looks like ours to Odoo: a new period would change it.
                line.with_context(
                    sale_write_from_compute=True
                ).technical_price_unit = line._pan_get_auto_price()
        rentals._pan_refresh_price()
        rentals._pan_make_deposit()
        confirmed = rentals.filtered(lambda line: line.state == "sale")
        confirmed.order_id._pan_check_prices()
        confirmed.order_id._pan_take_free(promised)
        rentals.order_id._pan_drop_hold()
        return lines

    def _check_line_unlink(self):
        """Costs of a return that did not happen after all are not kept as an empty line, nor those of a longer rental
        that is short again."""
        lines = super()._check_line_unlink()
        return lines.filtered(
            lambda line: (
                not line._pan_is_dead_deposit()
                and (
                    line.pan_cost_kind not in ("late", "lost")
                    or line.product_uom_qty
                    or line.invoice_lines
                )
                and (
                    line.pan_cost_kind != "longer"
                    or line.price_unit
                    or line.invoice_lines
                )
            )
        )

    def _pan_refuse_counts(self, vals_list):
        """Only a pick-up or return changes what is away, and only confirming says whether there is one."""
        if not self.env.su and any("pan_has_pickup" in vals for vals in vals_list):
            raise UserError(
                self.env._("Pick-up and Return is set on the product, for new orders.")
            )
        for line, vals in zip(self, vals_list):
            counted = {
                "qty_delivered": line._pan_sum_handovers("pickup"),
                "pan_qty_returned": line._pan_sum_handovers("return"),
                "pan_qty_lost": line._pan_sum_handovers("lost"),
            }
            counted["pan_qty_out"] = (
                counted["qty_delivered"]
                - counted["pan_qty_returned"]
                - counted["pan_qty_lost"]
            )
            counted = {
                name: line._pan_in_line_unit(count) for name, count in counted.items()
            }
            counted["qty_delivered"] = line._pan_get_delivered()
            if line.pan_is_rental and any(
                line.product_uom_id.compare(vals[name] or 0.0, count)
                for name, count in counted.items()
                if name in vals
            ):
                raise UserError(
                    self.env._("Use Pick Up and Return to say what is away.")
                )

    def write(self, vals):
        period = {
            name: vals[name]
            for name in ("pan_rental_start", "pan_rental_stop")
            if name in vals
        }
        if period:
            # Both at once, so that they are never checked half changed.
            vals = {name: value for name, value in vals.items() if name not in period}
            self.order_id.write(period)
        if not vals:
            return True
        self._pan_refuse_refund(vals)
        rentals = self.filtered("pan_is_rental")
        rentals._pan_refuse_counts([vals] * len(rentals))
        guessed = self.browse()
        if (
            rentals
            and rentals == self
            and not self.env.context.get("sale_write_from_compute")
            and vals.get("price_unit") is not None
            and vals.get("price_unit") == vals.get("technical_price_unit")
        ):
            # What a screen worked out, maybe with a period that changed since. The server does it again.
            guessed = self
            vals = {
                name: value
                for name, value in vals.items()
                if name not in ("price_unit", "technical_price_unit")
            }
        if "pan_is_rental" in vals and any(
            line.pan_is_rental != bool(vals["pan_is_rental"])
            and (
                line.state != "draft" and line.state != "sent" or line._pan_get_picked()
            )
            for line in self
        ):
            raise UserError(
                self.env._("Rented or sold can only change on a quotation.")
            )
        if "product_uom_qty" in vals:
            for line in rentals:
                picked, unit = line._pan_get_picked(), line.product_id.uom_id
                asked = line._pan_in_product_unit(vals["product_uom_qty"])
                if picked and unit.compare(asked, picked) < 0:
                    raise UserError(
                        self.env._(
                            "%(product)s: %(quantity)s are picked up, the order cannot be for less.",
                            product=line.product_id.display_name,
                            quantity=format_quantity(self.env, picked),
                        )
                    )
        promised = (
            self.order_id._pan_get_promised() if FREE_FIELDS & vals.keys() else {}
        )
        quantities = {line: line.product_uom_qty for line in rentals}
        agreed = {}
        if "product_uom_qty" in vals and not vals.keys() & {
            "product_id",
            "product_uom_id",
            "price_unit",
        }:
            agreed = rentals._pan_get_agreed()
        result = super().write(vals)
        guessed._pan_refresh_price()
        rentals._pan_keep_agreed(agreed)
        if rentals and "product_uom_qty" in vals:
            for line in rentals:
                # Pieces that come back earlier did not pay for all of these, new ones do.
                more = line.product_uom_qty - quantities[line]
                for cost in line._pan_get_longer() if more else ():
                    cost.product_uom_qty = max(cost.product_uom_qty + more, 0.0)
        if FREE_FIELDS & vals.keys():
            self.filtered(
                lambda line: line.pan_is_rental and line.state == "sale"
            ).order_id._pan_take_free(promised)
            self.order_id._pan_drop_hold()
        if {"product_id", "pan_is_rental"} & vals.keys():
            self._pan_make_deposit(refresh=True)
        if FREE_FIELDS & vals.keys():
            self._pan_set_deposit()
        return result

    def unlink(self):
        """What was made for a line goes with it, and the total of the order knows."""
        return super(SaleOrderLine, self | self.pan_cost_ids).unlink()

    # ----------------------------------------------------------------------------------------------- invoice

    def _prepare_invoice_line(self, **optional_values):
        values = super()._prepare_invoice_line(**optional_values)
        if self.pan_is_rental and not self.display_type:
            start, stop = self.order_id._pan_format_period()
            values["name"] = f"{values['name']}\n{start} - {stop}"
        if self.pan_cost_kind in DEPOSIT:
            values["account_id"] = self._pan_get_deposit_account().id
            values["extra_tax_data"] = {"computation_key": self._pan_get_deposit_key()}
        return values

    def _pan_get_document_details(self):
        """Lines of text under a product on the pick-up document."""
        self.ensure_one()
        return []
