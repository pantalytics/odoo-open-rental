# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
# ruff: noqa: F821
"""Read by `odoo shell`: random rentals beside a second, simple bookkeeping, and every difference between the two.

Two companies on two sides of the ocean, three warehouses, goods in dozens, with serial numbers, with lots and without
Inventory. Orders are made, confirmed (also when not free), moved, picked up and returned in parts, also at another shop, lost,
undone, invoiced and credited, and goods go from shop to shop, while the clock runs. Nothing is saved.

    (echo "SEED, STEPS = 1, 500"; cat tools/random_run/*.py) | odoo shell -d DATABASE_WITH_PAN_RENTAL_STOCK

The files are read as one: the company, the bookkeeping, the checks, the money, the steps. It ends with
`RANDOM RUN: seed, steps, differences`.
"""

import random
from datetime import datetime, timedelta

from odoo import fields

SEED = globals().get("SEED", 1)
STEPS = globals().get("STEPS", 200)
dice = random.Random(SEED)
FOREVER = datetime.max
DAY = timedelta(hours=24)
clock = [datetime(2027, 3, 1, 8, 0)]
fields.Datetime.now = staticmethod(lambda *a: clock[0])
fields.Datetime.today = staticmethod(lambda *a: clock[0].replace(hour=0, minute=0))
fields.Date.today = staticmethod(lambda *a: clock[0].date())
fields.Date.context_today = staticmethod(
    lambda record, timestamp=None: (timestamp or clock[0]).date()
)

# ------------------------------------------------------------------------------------------------- the company
su = env(context={**env.context, "tracking_disable": True})
ref = env.ref
ref("base.EUR").active = True
AMS = env.company
NYC = su["res.company"].create({"name": f"Random {SEED}"})
AMS.write({"pan_rental_tz": "Europe/Amsterdam", "pan_late_margin_hours": 1.0})
NYC.write({"pan_rental_tz": "America/New_York", "pan_late_margin_hours": 0.0})
env["account.chart.template"].try_loading(
    "generic_coa", company=NYC, install_demo=False
)
env.flush_all()
env.cr.execute(
    "UPDATE res_company SET currency_id = %s WHERE id = %s",
    (ref("base.EUR").id, NYC.id),
)
env.cr.execute(
    "UPDATE res_company SET currency_id = %s WHERE id = %s",
    (ref("base.USD").id, AMS.id),
)
env.invalidate_all()
su["product.pricelist"].search([]).active = False
su["res.currency.rate"].search([("company_id", "in", (AMS | NYC).ids)]).unlink()
# A dollar is 0.80 euro in both.
su["res.currency.rate"].create(
    [
        {
            "currency_id": ref("base.EUR").id,
            "company_id": AMS.id,
            "name": "2020-01-01",
            "company_rate": 0.8,
        },
        {
            "currency_id": ref("base.USD").id,
            "company_id": NYC.id,
            "name": "2020-01-01",
            "company_rate": 1.25,
        },
    ]
)
RATE = {AMS.id: 1.0, NYC.id: 0.8}
user = su["res.users"].create(
    {
        "name": "Random",
        "login": f"random-{SEED}",
        "tz": "Asia/Tokyo",
        "company_id": AMS.id,
        "company_ids": [(6, 0, (AMS | NYC).ids)],
        "group_ids": [
            (4, ref(name).id)
            for name in (
                "sales_team.group_sale_manager",
                "account.group_account_invoice",
                "uom.group_uom",
                "stock.group_stock_multi_locations",
            )
        ],
    }
)
houses = [
    su["stock.warehouse"].create(
        {"name": f"{code}{SEED}", "code": f"{code}{SEED % 1000}", "company_id": co.id}
    )
    for code, co in (("A", AMS), ("B", AMS), ("C", NYC))
]
customer = su["res.partner"].create({"name": "Random customer"})

# {name: ([(unit, price)], hours of preparation, how many per warehouse, extra values)}
GOODS = {
    "chair": ([("day", 10), ("week", 50)], 2, (20, 8, 10), {"is_storable": True}),
    "drill": (
        [("hour", 3), ("half_day", 9), ("day", 20), ("month", 200)],
        0,
        (4, 2, 3),
        {"is_storable": True, "tracking": "serial"},
    ),
    "rope": ([("day", 0.5), ("week", 2)], 0.5, (60, 24, 36), {"is_storable": True}),
    "paint": (
        [("half_day", 4), ("day", 6)],
        0,
        (12, 6, 6),
        {"is_storable": True, "tracking": "lot"},
    ),
    "tent": ([("day", 100), ("week", 333.33)], 6, None, {}),
}
LATE_DAY, LATE_HOUR, SALES_PRICE = 15, 4, 7
DEPOSIT = {"chair": 12.35, "drill": 50, "rope": 0.35}
for company in (AMS, NYC):
    company.pan_deposit_account_id = su["account.account"].create(
        {
            "name": "Deposits",
            "code": "219900",
            "account_type": "liability_current",
            "reconcile": True,
            "company_ids": [(6, 0, company.ids)],
        }
    )
products = {}
shelf = {}
tents = {AMS.id: 5.0, NYC.id: 3.0}
for name, (prices, preparation, numbers, extra) in GOODS.items():
    products[name] = product = (
        su["product.template"]
        .create(
            {
                "name": name,
                "type": "consu",
                "pan_rent_ok": True,
                "taxes_id": [(5,)],
                "list_price": SALES_PRICE,
                "invoice_policy": "order",
                "pan_late_price_day": LATE_DAY,
                "pan_late_price_hour": LATE_HOUR,
                "pan_preparation_hours": preparation,
                "pan_deposit": DEPOSIT.get(name, 0),
                "pan_rental_price_ids": [
                    (0, 0, {"period_id": ref(f"pan_rental.period_{u}").id, "price": p})
                    for u, p in prices
                ],
                **extra,
            }
        )
        .product_variant_id
    )
    if not numbers:
        for company in (AMS, NYC):
            product.with_company(company).pan_rental_pieces = tents[company.id]
        continue
    for house, number in zip(houses, numbers):
        shelf[name, house.id] = float(number)
        parts = {"serial": number, "lot": 2}.get(product.tracking, 1)
        for part in range(parts):
            lot = product.tracking != "none" and su["stock.lot"].create(
                {
                    "name": f"{name}-{house.code}-{part}",
                    "product_id": product.id,
                    "company_id": house.company_id.id,
                }
            )
            su["stock.quant"]._update_available_quantity(
                product, house.lot_stock_id, number / parts, lot_id=lot or None
            )
UNIT, DOZEN = ref("uom.product_uom_unit"), ref("uom.product_uom_dozen")
