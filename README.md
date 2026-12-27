# Open Rental for Odoo Community

Renting out tools, party goods or bikes, on Odoo 19 Community. A rental is a sales order with a period: Odoo finds the
price, says what is free, never promises the same piece twice, and knows what is away and what is late.

![The schedule](docs/screens/schedule-moved-1440.png)

**In development.** Nothing here is released yet. What the app has to do is in [docs/DESIGN.md](docs/DESIGN.md). What
was tried, and how, is in [docs/SCENARIOS.md](docs/SCENARIOS.md).

## Modules

| Module | What | Needs |
|---|---|---|
| `pan_rental` | The app: prices per period, rental orders, what is free, pick-up and return, late costs, reports | Sales |
| `pan_rental_stock` | Serial numbers, what is on the shelf, the location At Customers | Inventory |
| `pan_rental_schedule` | The timeline, a row per product or piece | `pan_web_gantt` of [Open Planning](https://github.com/pantalytics/odoo-open-planning) |
| `pan_website_rental` | Renting on the website | eCommerce |
| `pan_website_rental_stock` | The website with Inventory | the two above it |
| `pan_rental_repair` | A piece in repair is not rented out | Repairs |
| `pan_website_rental_comparison` | Comparing products shows the rental price | Product Comparison |
| `pan_rental_loyalty` | Coupons leave the deposit alone | Coupons & Loyalty |
| `pan_rental_timesheet` | Tasks and hours beside a rental | Project and Timesheets, with Sales |
| `pan_rental_pos` | A rental is paid from the sales order, not at the till | Point of Sale |
| `pan_rental_planning` | Rooms and people: free when they are free in Planning, with a shift per rental | `pan_planning_sale` of Open Planning |

All LGPL-3. Every module but the first installs itself when what it needs is there.

## What it does

- **Prices** per hour, day, night, week, month or a period of your own, per variant and per pricelist, or one price
  whatever the length. The cheapest wins.
- **What is free** is on the order before it is confirmed. What does not fit is refused, also when two people confirm at once.
  A sales administrator can confirm it anyway; the order is then marked Short.
- **Pick-up and return** in two clicks, in parts when needed, with Undo.
- **Late**: the costs are shown at the return and become a line on the order.
- **Not coming back**: broken or gone at the return, off the count or out of stock, with a line at the sales price.
- **Rooms and insurances**: a service starts and ends by the clock, unless you want a pick-up and a return.
- **Rooms and people of Planning**: a hotel room or a photographer is free when Planning says so. Confirming plans
  the shift, and it follows the order.
- **Deposit** per piece: a line of its own, booked as money you hold. Refund Deposit makes the credit note, whole or less
  what is kept for damage, late or lost.
- **Serial numbers**: Pick Up offers the pieces that are free until the return.
- **Two shops**: free per warehouse, how many the other shop has, and bringing back at another shop than where it was taken.
- **Delivery List** for the driver: address, phone and goods, by day and time.
- **Longer or shorter** after the invoice: a line with the difference.
- **Schedule**: drag an order to another day, or draw a new one.
- **Website**: the shop shows what is free on the days a customer wants. A calendar shows the days that are gone, and they see the price of their period. Paying holds the goods.

Not there: kits, delivery orders and routes, paying a rental in Point of Sale. The whole list is at the end of the decisions in
[docs/DESIGN.md](docs/DESIGN.md).

## Installing

1. Get this repository on the server, branch `19.0` once there is a release, `main` until then. For the schedule also Open
   Planning; only its folder `pan_web_gantt` is needed. To rent rooms and people, install its Planning as well.
2. Put the folders on `addons_path`, next to Odoo's own.
3. Restart Odoo, choose Update Apps List, and install Open Rental.
4. On a product tick Rental and fill in the prices. Without Inventory also how many there are.
5. For deposits, choose the Deposit Account in the settings of Rental: a liability account that allows reconciliation.

Who may sell may rent out; a sales administrator sets up. For the website, publish a delivery method: Odoo asks for one.
To let customers pick up at the shop, install Odoo's own Click & Collect (`website_sale_collect`), part of Community.

To update: get the new version, restart Odoo, upgrade Open Rental, then Update Apps List. A new version can bring a new module for
an app that was there already, such as coupons, repairs, timesheets or Point of Sale; Odoo does not install that by itself then, so install it from Apps.
Orders from before Deposits get none, until somebody uses Update Prices on a quotation.

The schedule needs `pan_web_gantt` 19.0.1.2.0 or later.

## Licence

LGPL-3.0 or later, by Pantalytics B.V. Not affiliated with Odoo S.A.
