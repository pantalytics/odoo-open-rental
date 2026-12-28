# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).


def post_init_hook(env):
    products = env["product.template"].with_context(active_test=False)
    products.search([("pan_is_planned", "=", True)])._pan_plan_rented()
