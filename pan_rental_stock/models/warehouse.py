# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.addons.pan_rental.tools import format_quantity
from odoo.exceptions import UserError
from odoo.fields import Domain


class ResCompany(models.Model):
    _inherit = "res.company"

    def _pan_get_warehouses(self):
        """The shops of this company. A second one is what turns on everything about them."""
        self.ensure_one()
        return self.env["stock.warehouse"].sudo().search([("company_id", "=", self.id)])


class SaleOrder(models.Model):
    """A company with more than one shop: each is a warehouse, and an order is picked up in one."""

    _inherit = "sale.order"

    pan_has_warehouses = fields.Boolean(compute="_compute_pan_has_warehouses")
    pan_free_elsewhere = fields.Text(compute="_compute_pan_free_elsewhere")

    @api.depends("company_id")
    def _compute_pan_has_warehouses(self):
        for company, orders in self.grouped("company_id").items():
            company = company or self.env.company
            orders.pan_has_warehouses = len(company._pan_get_warehouses()) > 1

    @api.depends("warehouse_id")
    def _compute_pan_free(self):
        return super()._compute_pan_free()

    @api.depends("pan_rental_warning")
    def _compute_pan_free_elsewhere(self):
        """What the other shops have of what is not free here. For one order on the screen, not for a list."""
        self.pan_free_elsewhere = False
        orders = self.filtered(
            lambda order: (
                order.pan_rental_warning
                and order.pan_has_warehouses
                and not order._pan_get_period_problem()
            )
        )
        shortages = orders._pan_get_shortages()
        for order in orders:
            texts = []
            company = order.company_id or self.env.company
            others = company._pan_get_warehouses() - order.warehouse_id._origin.sudo()
            products = self.env["product.product"].union(
                *(product._origin for product, _need, _free in shortages[order])
            )
            products = products.filtered("is_storable")
            for warehouse in others if products else ():
                free = products._pan_get_free(
                    order.pan_rental_start,
                    order.pan_rental_stop,
                    company,
                    warehouse,
                    order,
                )
                texts += [
                    self.env._(
                        "%(product)s: %(free)s free in %(warehouse)s.",
                        product=product.with_context(
                            display_default_code=False
                        ).display_name,
                        free=format_quantity(self.env, free[product]),
                        warehouse=warehouse.name,
                    )
                    for product in products
                    if product.uom_id.compare(free[product], 0) > 0
                ]
            order.pan_free_elsewhere = "\n".join(texts)

    def write(self, vals):
        if "warehouse_id" in vals:
            moved = self.filtered(
                lambda order: (
                    order.pan_is_rental
                    and order.warehouse_id.id != vals["warehouse_id"]
                )
            )
            for order in moved:
                if any(line.pan_qty_out > 0 for line in order._pan_get_rental_lines()):
                    raise UserError(
                        self.env._(
                            "%s is picked up already. Where it comes back is chosen at the return.",
                            order.name,
                        )
                    )
            moved._pan_check_deliveries()
            # What is held for a customer who pays was looked up in the other shop.
            moved._pan_drop_hold()
        return super().write(vals)

    def _pan_check_deliveries(self):
        """Sold goods on a confirmed order have Odoo's own delivery, and that stays in the old shop. Cancelling only the
        delivery leaves them without one; confirming again makes one in the new shop for what is still to deliver."""
        for order in self.filtered(lambda order: order.state == "sale"):
            pickings = order.sudo().picking_ids.filtered(
                lambda picking: picking.state != "cancel"
            )
            if pickings:
                raise UserError(
                    self.env._(
                        "%(order)s has delivery %(deliveries)s: to change the warehouse, cancel the order, set it "
                        "to quotation, choose the warehouse and confirm again.",
                        order=order.name,
                        deliveries=", ".join(pickings.mapped("name")),
                    )
                )

    @api.model
    def _pan_get_short_at(self, warehouse, products):
        """Orders that wait for these products in this shop, and are short of them."""
        waiting = self.sudo().search(
            [
                ("pan_can_pickup", "=", True),
                ("pan_rental_stop", ">", fields.Datetime.now()),
                ("warehouse_id", "=", warehouse.id),
                ("order_line", "any", [("product_id", "in", products.ids)]),
            ]
        )
        shortages = waiting._pan_get_shortages()
        return waiting.filtered(
            lambda order: any(short[0] in products for short in shortages[order])
        )


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.model
    def _pan_let_go(self, lots, company, warehouse=None):
        """These pieces are in this shop from now on, or gone for good without one. Who was promised one elsewhere
        gets another; is there none, then that order is short, and the piece is not promised twice."""
        elsewhere = (
            Domain("order_id.warehouse_id", "!=", warehouse.id)
            if warehouse
            else Domain.TRUE
        )
        lines = self.sudo().search(
            self.env["product.product"]._pan_get_away_domain(company)
            & Domain("pan_lot_ids", "in", lots.ids)
            & elsewhere
        )
        lines = lines.filtered(
            lambda line: set(line._pan_get_lots("pickup")) & set(lots.ids)
        )
        lines.order_id._pan_choose_pieces()
