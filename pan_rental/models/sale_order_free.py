# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

from ..tools import format_quantity

HOLD = timedelta(minutes=30)
HOLD_PENDING = timedelta(days=7)


class SaleOrder(models.Model):
    """What is free, and that nobody gets what is not."""

    _inherit = "sale.order"

    pan_rental_warning = fields.Text(compute="_compute_pan_free")
    pan_has_new_price = fields.Boolean(compute="_compute_pan_free")
    pan_none_product_id = fields.Many2one(
        "product.product",
        compute="_compute_pan_free",
        help="There are none of it at all, and the user may say how many there are.",
    )
    pan_is_short = fields.Boolean(
        string="Short",
        compute="_compute_pan_free",
        search="_search_pan_is_short",
        help="Promised, but not enough pieces are free any more.",
    )

    pan_has_other_unit = fields.Boolean(compute="_compute_pan_has_other_unit")

    @api.depends("order_line.product_uom_id", "order_line.product_id.uom_id")
    def _compute_pan_has_other_unit(self):
        """Dozens of a product that is counted by the piece: only then the column Unit says something."""
        for order in self:
            order.pan_has_other_unit = any(
                line.product_id and line.product_uom_id != line.product_id.uom_id
                for line in order.order_line
            )

    def _pan_get_warehouse(self):
        """Where the pieces are counted; nothing without Inventory."""
        return False

    def _pan_get_needs(self):
        """What this order has or still gets, per product in its own unit."""
        self.ensure_one()
        needs = defaultdict(float)
        for line in self._pan_get_rental_lines():
            if line.product_id:
                needs[line.product_id] += line._pan_in_product_unit(
                    line._pan_get_kept()
                )
        return {product: need for product, need in needs.items() if need > 0}

    def _pan_get_free(self):
        """How many are free for each order in its period: ``{order: {product: quantity or None}}``. The order
        itself does not count. One search for all orders of a company."""
        result = {order: {} for order in self}
        todo = self.filtered(
            lambda order: (
                order.pan_is_rental
                and order.pan_rental_start
                and order.pan_rental_stop
                and order.pan_rental_stop > order.pan_rental_start
            )
        )
        groups = todo.grouped(
            lambda order: (
                order.company_id or self.env.company,
                order._pan_get_warehouse(),
            )
        )
        for (company, warehouse), orders in groups.items():
            products = orders._pan_get_rental_lines().product_id._origin
            pieces = products._pan_get_pieces(company, warehouse)
            counted = products.filtered(lambda product: pieces[product] is not None)
            away = {}
            if counted:
                preparation = max(counted.sudo().mapped("pan_preparation_hours"))
                away = counted._pan_get_away(
                    min(orders.mapped("pan_rental_start"))
                    - timedelta(hours=preparation),
                    max(orders.mapped("pan_rental_stop")),
                    company,
                    warehouse,
                )
            for order in orders:
                for product in order._pan_get_rental_lines().product_id._origin:
                    result[order][product] = product._pan_count_free(
                        pieces[product],
                        away.get(product, ()),
                        order.pan_rental_start,
                        order.pan_rental_stop,
                        order,
                    )
        return result

    def _pan_get_shortages(self):
        """``{order: [(product, needed, free)]}`` for products that do not fit."""
        free = self._pan_get_free()
        result = {}
        for order in self:
            result[order] = [
                (product, need, max(free[order].get(product._origin), 0.0))
                for product, need in order._pan_get_needs().items()
                if free[order].get(product._origin) is not None
                and product.uom_id.compare(need, free[order][product._origin]) > 0
            ]
        return result

    def _pan_get_none(self, products):
        """Of which products there are no pieces at all, in no warehouse and at no customer."""
        self.ensure_one()
        pieces = products._origin._pan_get_pieces(self.company_id or self.env.company)
        return products.filtered(
            lambda product: product.uom_id.is_zero(pieces[product._origin] or 0.0)
        )

    def action_pan_set_pieces(self):
        self.ensure_one()
        return self.pan_none_product_id._pan_action_set_pieces()

    def _pan_format_shortage(self, product, need, free):
        if not free and self._pan_get_none(product):
            return self.env._(
                "%s: there are none.",
                product.with_context(display_default_code=False).display_name,
            )
        return self.env._(
            "%(product)s: %(need)s asked, %(free)s free in this period.",
            product=product.with_context(display_default_code=False).display_name,
            need=format_quantity(self.env, need),
            free=format_quantity(self.env, free),
        )

    def _pan_explain_free(self, product, quantity, free):
        """What a customer reads who asks for more than there are, or an empty text."""
        if free is None or product.uom_id.compare(quantity, free) <= 0:
            return ""
        if product.uom_id.compare(free, 0) <= 0:
            return self.env._("Not available in this period.")
        return self.env._(
            "Only %s available in this period.",
            format_quantity(self.env, product.uom_id.round(free)),
        )

    def _pan_get_promised(self):
        """What confirmed orders have now, to compare with after a change."""
        return {
            order: (
                order.pan_rental_start,
                order.pan_rental_stop,
                order._pan_get_warehouse(),
                order._pan_get_needs(),
            )
            for order in self
            if order.pan_is_rental and order.state == "sale"
        }

    def _pan_was_promised(self, promised, product, need):
        """Whether the order had this already: as many, in the same place and at least as long."""
        self.ensure_one()
        if self not in promised:
            return False
        start, stop, warehouse, needs = promised[self]
        return (
            product.uom_id.compare(need, needs.get(product, 0.0)) <= 0
            and self.pan_rental_start >= start
            and self.pan_rental_stop <= stop
            and (
                not product._pan_is_in_shop() or self._pan_get_warehouse() == warehouse
            )
        )

    def _pan_take_free(self, promised):
        """Refuses when a confirmed order takes more than is free. Nobody else can take of the same products until
        this transaction is done.

        :param promised: what the orders had before; less than that is never refused, also when it is short
        """
        later = self.env.context.get("pan_take_later", ())
        orders = self.filtered(
            lambda order: (
                order.pan_is_rental and order.state == "sale" and order.id not in later
            )
        )
        orders._pan_take(promised)

    def _pan_take(self, promised=None, refuse=True):
        products = self._pan_get_rental_lines().product_id
        if not products:
            return
        self.env["pan.rental.guard"].sudo()._take(products)
        problems = [
            order._pan_format_shortage(product, need, free)
            for order, shortages in (
                self._pan_get_shortages() if refuse else {}
            ).items()
            for product, need, free in shortages
            if not order._pan_was_promised(promised or {}, product, need)
        ]
        if problems and not self._pan_may_be_short():
            raise UserError("\n".join([self.env._("Not enough free."), *problems]))
        self._pan_choose_pieces()

    def _pan_choose_pieces(self):
        """Which pieces, for goods that are followed one by one. As many as are free."""

    def _pan_may_be_short(self):
        """Whether somebody who may do that said yes to it."""
        return False

    def _pan_get_others(self, product):
        """Who has the pieces of a product in the period of this order: other orders, and what leaves for good is an
        empty one."""
        self.ensure_one()
        begin = self.pan_rental_start - timedelta(
            hours=product.sudo().pan_preparation_hours
        )
        away = product._pan_get_away(
            begin, self.pan_rental_stop, self.company_id, self._pan_get_warehouse()
        )[product]
        return self.browse().union(
            *(
                use.order
                for use in product._pan_drop_own(away, self)
                if use.start < self.pan_rental_stop and use.stop > begin
            )
        )

    def _pan_get_short_others(self, product):
        """Orders that wait for a product and are short of it while this order has it."""
        self.ensure_one()
        others = (
            self.sudo()
            ._pan_get_others(product)
            .filtered(lambda order: order.state == "sale" and order._pan_is_waiting())
        )
        shortages = others._pan_get_shortages()
        return others.filtered(
            lambda order: product in [short[0] for short in shortages[order]]
        )

    # ----------------------------------------------------------------------------------------------- on screen

    @api.depends(
        "state",
        "pan_is_rental",
        "pan_rental_start",
        "pan_rental_stop",
        "company_id",
        "order_line.product_id",
        "order_line.product_uom_id",
        "order_line.product_uom_qty",
        "order_line.pan_is_rental",
        "order_line.pan_qty_returned",
        "order_line.pan_qty_lost",
        "order_line.price_unit",
        "order_line.pan_cost_kind",
        "pan_new_deposit",
        "company_id.pan_deposit_account_id",
    )
    def _compute_pan_free(self):
        open_orders = self.filtered(
            lambda order: (
                order.pan_is_rental
                and order.state in ("draft", "sent", "sale")
                and (order.state != "sale" or order._pan_is_waiting())
            )
        )
        shortages = open_orders._pan_get_shortages()
        self.pan_has_new_price = False
        for order in self:
            short = shortages.get(order, [])
            texts = [order._pan_format_shortage(*shortage) for shortage in short]
            problem = order in open_orders and order._pan_get_period_problem()
            if problem:
                # Whether it is free, and what it costs, is of no use before the dates are right.
                texts = [problem]
            elif order in open_orders and order.state != "sale":
                texts += [
                    line._pan_format_no_quantity()
                    for line in order._pan_get_rental_lines()
                    if line._pan_has_no_quantity()
                ]
                for product in (
                    order._pan_get_rental_lines()
                    .filtered(
                        lambda line: (
                            line.product_id
                            and not line.price_unit
                            and not line.pan_rental_price_id
                        )
                    )
                    .product_id
                ):
                    texts.append(
                        self.env._("%s has no rental price.", product.display_name)
                    )
                new = order._pan_get_rental_lines().filtered(
                    lambda line: line._pan_has_new_price()
                )
                texts += dict.fromkeys(line._pan_format_new_price() for line in new)
                order.pan_has_new_price = bool(new)
                if order._pan_misses_deposit_account():
                    texts.append(order.company_id._pan_format_no_deposit_account())
            order.pan_none_product_id = not problem and next(
                (
                    product._origin
                    for product, _need, free in short
                    if not free
                    and order._pan_get_none(product)
                    and product._origin._pan_may_set_pieces()
                ),
                False,
            )
            order.pan_rental_warning = "\n".join(texts)
            order.pan_is_short = bool(short) and order.state == "sale"

    def _pan_is_waiting(self):
        """Whether pieces are still to come. A room that nobody hands over is, until the period is over."""
        now = fields.Datetime.now()
        return any(
            line._pan_get_waiting() > 0
            and (line._pan_has_pickup() or line.pan_rental_stop > now)
            for line in self._pan_get_rental_lines()
        )

    @api.model
    def _search_pan_is_short(self, operator, value):
        if operator != "in":
            return NotImplemented
        domain = Domain(
            [
                "|",
                ("pan_can_pickup", "=", True),
                "&",
                # Also when the drill beside the room is back already.
                ("state", "=", "sale"),
                ("order_line.product_id.type", "=", "service"),
                ("pan_rental_stop", ">", fields.Datetime.now()),
            ]
        )
        groups = self.search(domain).grouped(
            lambda order: (order.company_id, order._pan_get_warehouse())
        )
        short = self.browse()
        for (company, warehouse), orders in groups.items():
            products = self.env["product.product"].browse(
                self.env["sale.order.line"]
                .sudo()
                ._read_group(
                    [("order_id", "in", orders.ids), ("pan_is_rental", "=", True)],
                    [],
                    ["product_id:recordset"],
                )[0][0]
                .ids
            )
            products = products._pan_get_overbooked(company, warehouse)
            short |= orders.filtered(
                lambda order, products=products: (
                    order._pan_get_rental_lines().product_id & products
                )
            ).filtered("pan_is_short")
        return Domain("id", "in", short.ids)

    # ------------------------------------------------------------------------------------------- paying online

    def _pan_hold(self, until=None):
        """Keeps the goods for a customer who is paying. Refused when they are not free any more."""
        for order in self.sudo().filtered(
            lambda o: o.pan_is_rental and o.state in ("draft", "sent")
        ):
            now = fields.Datetime.now()
            order._pan_take()
            if order._pan_misses_deposit_account():
                # Before the money comes in: it could not be booked, and the order not confirmed.
                raise UserError(
                    self.env._("This cannot be paid online now. Please contact us.")
                )
            order.pan_hold_until = max(order.pan_hold_until or now, until or now + HOLD)

    def _pan_drop_hold(self):
        """What is held was checked for the goods and the period of then. Something else is checked again."""
        self.filtered(
            lambda order: order.pan_hold_until and order.state in ("draft", "sent")
        ).pan_hold_until = False

    def _pan_hold_pending(self):
        """A transfer that is under way: the goods wait for it, not longer than makes sense."""
        now = fields.Datetime.now()
        for order in self.filtered("pan_is_rental"):
            until = max(min(now + HOLD_PENDING, order.pan_rental_start), now + HOLD)
            if order.state in ("draft", "sent"):
                order.pan_hold_until = until
