# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models
from odoo.addons.pan_rental.tools import format_quantity
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.http import request


class SaleOrder(models.Model):
    """The cart. One period for all that is rented, and what is bought beside it."""

    _inherit = "sale.order"

    @api.depends("website_id", "state")
    def _compute_pan_is_cart(self):
        for order in self:
            order.pan_is_cart = bool(order.website_id) and order.state == "draft"

    @api.model
    def _search_pan_is_cart(self, operator, value):
        if operator != "in":
            return NotImplemented
        return Domain("website_id", "!=", False) & Domain("state", "=", "draft")

    # ------------------------------------------------------------------------------------------------ period

    def _pan_check_same_period(self, start, stop):
        """Why a rental for this period cannot go in this cart, or an empty text."""
        if not self or not self._pan_get_rental_lines():
            return ""
        if (self.pan_rental_start, self.pan_rental_stop) == (start, stop):
            return ""
        return self.env._(
            "Your cart is for %(start)s to %(stop)s. Change the period in the cart for all of it.",
            **dict(zip(("start", "stop"), self._pan_format_period())),
        )

    def _pan_explain_free(self, product, quantity, free):
        if free is None or product.uom_id.compare(quantity, free) <= 0:
            return ""
        if product.uom_id.compare(free, 0) <= 0:
            return self.env._("Not available in this period.")
        return self.env._(
            "Only %s available in this period.",
            format_quantity(self.env, product.uom_id.round(free)),
        )

    def _pan_set_web_period(self, start, stop):
        """The cart becomes a rental for this period; what is bought in it stays bought."""
        self.ensure_one()
        with self.order_line._pan_keep_rented():
            self.write(
                {
                    "pan_is_rental": True,
                    "pan_rental_start": start,
                    "pan_rental_stop": stop,
                }
            )

    def _pan_move_web_period(self, start, stop):
        """Another period for what is in the cart. All of it fits, or nothing changes and the answer says why."""
        self.ensure_one()
        start, stop, problem = self.company_id._pan_read_web_period(
            start, stop, self._pan_is_by_night()
        )
        if problem:
            return problem
        try:
            with self.env.cr.savepoint():
                self._pan_set_web_period(start, stop)
                self.env.flush_all()
                problem = self._pan_get_cart_problem()
                if problem:
                    raise UserError(problem)
        except UserError as error:
            self.env.invalidate_all()
            return str(error)
        self._verify_cart_after_update()
        return ""

    def _pan_is_by_night(self):
        """Whether all that is rented in this cart is only rented by the night."""
        return self._pan_get_rental_lines().product_id._pan_is_by_night(
            self.pricelist_id
        )

    def _pan_get_cart_problem(self):
        """Why this cart cannot be ordered, or an empty text."""
        self.ensure_one()
        lines = self._pan_get_rental_lines()
        lost = self.order_line.filtered(
            lambda line: (
                line.product_id
                and not line.pan_is_rental
                and not line.is_delivery
                and line.product_template_id._pan_is_only_rented()
            )
        )
        if lost:
            return self.env._(
                "%s is only for rent. Remove it, and add it again with a period.",
                lost[0]
                .product_id.with_context(display_default_code=False)
                .display_name,
            )
        if not lines:
            return ""
        problem = self.company_id._pan_check_web_period(
            self.pan_rental_start, self.pan_rental_stop, self._pan_is_by_night()
        )
        if problem:
            return problem
        deposits = lines._pan_get_deposit_lines()
        if deposits and not self.company_id._pan_get_deposit_account(check=False):
            return self.env._(
                "%s cannot be rented online now. Please contact us.",
                deposits[0]
                .pan_cost_of_id.product_id.with_context(display_default_code=False)
                .display_name,
            )
        for line in lines:
            if not line.price_unit and not line.pan_rental_price_id:
                return self.env._(
                    "%s is not for rent in this period.",
                    line.product_id.with_context(
                        display_default_code=False
                    ).display_name,
                )
        return "\n".join(
            self._pan_format_shortage(*shortage)
            for shortage in self._pan_get_shortages()[self]
        )

    def _pan_get_web_warehouse(self):
        """Where the pieces of this cart are counted, also when there is no cart yet."""
        website = request.website
        return (
            self
            or self.sudo().new(
                {"company_id": website.company_id.id, "website_id": website.id}
            )
        )._pan_get_warehouse()

    def _pan_get_web_taken_days(self):
        """The days on which something of this cart is not free."""
        self.ensure_one()
        days = set()
        for product, quantity in self._pan_get_needs().items():
            days |= product._pan_get_web_taken_days(quantity, self)
        return days

    # -------------------------------------------------------------------------------------------------- cart

    def _cart_add(
        self,
        product_id,
        quantity=1.0,
        *,
        pan_rental_start=None,
        pan_rental_stop=None,
        **kwargs,
    ):
        self.ensure_one()
        if not pan_rental_start and not pan_rental_stop:
            return super(SaleOrder, self.with_context(pan_web_rental=False))._cart_add(
                product_id, quantity, **kwargs
            )
        product = self.env["product.product"].browse(product_id)
        company = self.company_id
        start, stop, problem = company._pan_read_web_period(
            pan_rental_start,
            pan_rental_stop,
            product._pan_is_by_night(self.pricelist_id),
        )
        if not product.pan_rent_ok:
            problem = self.env._("This is not for rent.")
        problem = problem or self._pan_check_same_period(start, stop)
        if (
            not problem
            and not product._pan_get_rental_price(
                start, stop, self.pricelist_id, company._pan_get_rental_tz()
            )[0]
        ):
            problem = self.env._("This is not for rent in this period.")
        if problem:
            raise UserError(problem)
        self._pan_set_web_period(start, stop)
        cart = self.with_context(pan_web_rental=True)
        # All of it or nothing: fewer than asked is not what somebody planned a party with.
        free = self._pan_get_free_for(product)
        if free is not None:
            free = max(free - self._pan_get_needs().get(product, 0.0), 0.0)
            problem = self._pan_explain_free(product, quantity, free)
            if problem:
                raise UserError(problem)
        return super(SaleOrder, cart)._cart_add(product_id, quantity, **kwargs)

    def _cart_update_line_quantity(self, line_id, quantity, **kwargs):
        line = self.order_line.filtered(lambda sol: sol.id == line_id)
        if line.pan_cost_of_id:
            # It follows what is rented. Odoo then says to refresh the page.
            line_id = False
        return super(
            SaleOrder, self.with_context(pan_web_rental=line.pan_is_rental)
        )._cart_update_line_quantity(line_id, quantity, **kwargs)

    def _cart_find_product_line(self, product_id, uom_id, **kwargs):
        """Rented and bought are two lines."""
        rented = bool(self.env.context.get("pan_web_rental"))
        return (
            super()
            ._cart_find_product_line(product_id, uom_id, **kwargs)
            .filtered(lambda line: line.pan_is_rental == rented)
        )

    def _prepare_order_line_values(self, product_id, quantity, uom_id, **kwargs):
        values = super()._prepare_order_line_values(
            product_id, quantity, uom_id, **kwargs
        )
        product = self.env["product.product"].browse(values["product_id"])
        rented = bool(self.env.context.get("pan_web_rental"))
        if not rented and product.product_tmpl_id._pan_is_only_rented():
            raise UserError(self.env._("Choose a pick-up and a return."))
        if self.pan_is_rental:
            # Something else that comes along, as an optional product, is bought when it is not for rent.
            values["pan_is_rental"] = rented and product.pan_rent_ok
        return values

    def _verify_updated_quantity(
        self, order_line, product_id, new_qty, uom_id, **kwargs
    ):
        product = self.env["product.product"].browse(product_id)
        if not self.env.context.get("pan_web_rental") or not product.pan_rent_ok:
            return super()._verify_updated_quantity(
                order_line, product_id, new_qty, uom_id, **kwargs
            )
        uom = self.env["uom.uom"].browse(uom_id)
        free = self._pan_get_free_for(product)
        if free is None:
            return new_qty, ""
        others = self._pan_get_rental_lines().filtered(
            lambda line: line.product_id == product and line != order_line
        )
        free -= sum(line._pan_in_product_unit(line.product_uom_qty) for line in others)
        free = product.uom_id._compute_quantity(
            max(free, 0.0), uom, rounding_method="DOWN"
        )
        problem = self._pan_explain_free(product, new_qty, free)
        before = order_line.product_uom_qty if order_line else 0.0
        if not problem or new_qty <= before:
            return new_qty, ""
        # Never fewer than there were: the cart says itself what does not fit any more.
        return max(free, before), problem

    def _pan_get_free_for(self, product):
        self.ensure_one()
        return product.sudo()._pan_get_free(
            self.pan_rental_start,
            self.pan_rental_stop,
            self.company_id,
            self._pan_get_warehouse(),
            self,
        )[product.sudo()]

    def _verify_cart_after_update(self):
        if (
            self.pan_is_rental
            and self.state == "draft"
            and not self._pan_get_rental_lines()
        ):
            self.write(
                {
                    "pan_is_rental": False,
                    "pan_rental_start": False,
                    "pan_rental_stop": False,
                }
            )
        return super()._verify_cart_after_update()

    def _pan_get_web_deposit(self):
        """The deposit in this cart, a row of its own beside the subtotal."""
        return sum(
            self._pan_get_rental_lines()
            ._pan_get_deposit_lines()
            .mapped("price_subtotal")
        )

    def _compute_amount_total_without_delivery(self):
        """A deposit does not make a delivery free."""
        deposits = self._pan_get_rental_lines()._pan_get_deposit_lines()
        return super()._compute_amount_total_without_delivery() - sum(
            deposits.mapped("price_total")
        )

    def _is_cart_ready(self):
        return super()._is_cart_ready() and not self._pan_get_cart_problem()

    def _check_cart_is_ready_to_be_paid(self):
        problem = self._pan_get_cart_problem()
        if problem:
            raise ValidationError(problem)
        return super()._check_cart_is_ready_to_be_paid()

    def _filter_can_send_abandoned_cart_mail(self):
        return (
            super()
            ._filter_can_send_abandoned_cart_mail()
            .filtered(lambda order: not order._pan_get_cart_problem())
        )
