# Open Rental: design

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.

## Goal

A company that rents out goods works on Odoo 19 Community without missing Enterprise's Rental, and can bring its
Enterprise data along.

**Done when:** a price per period; a quotation with a period; is it free, seen before promising it; pick-up and return,
also partly, also with lots and serial numbers; late with its costs; a schedule per product and per piece on the timeline
of Open Planning (`pan_web_gantt`); stock right at every moment; renting on the website; reports; every column of
Enterprise's rental apps has a place or a written reason.

**Whose seat:** a tool hirer (serial numbers, a counter, late returns), a party hirer (200 chairs, back dirty, picked up
in parts), a bike hirer (by the hour, on a website, paid at once). [SCENARIOS.md](SCENARIOS.md) walks through their days.

## Parts

| Module | What | Depends on |
|---|---|---|
| `pan_rental` | Periods, prices, rental orders, what is free, pick-up and return, late costs, reports | `sale_management` |
| `pan_rental_stock` | The goods move: serial numbers, what is on the shelf, the place At Customers | `pan_rental`, `sale_stock` |
| `pan_rental_schedule` | The timeline, a row per product or per piece | `pan_rental`, `pan_web_gantt` |
| `pan_website_rental` | Renting on the website | `pan_rental`, `website_sale` |

All LGPL-3, our own code. OCA's `sale_rental` and `rental_base` were not used: they rent through a separate service
product per item, which a hasty user does not find. `pan_rental_stock` installs itself with Inventory,
`pan_rental_schedule` with the timeline.

## Decisions

1. **A rental is a sales order** with a period. Invoices, portal, signing, payment and mails are Odoo's. Our fields carry `pan_`.
2. **One period per order.** Something for other days is another order. Goods that are sold can be on the same order.
3. **Which price wins.** A price has a period (1 day, 1 week) and may name variants and a pricelist. The order's pricelist
   goes before prices without one, a named variant before prices for all. Of what is left the cheapest total wins, counted
   in whole periods: 9 days at 10 a day or 50 a week is 90, not 2 weeks at 100. Periods are not mixed. The line says which.
   Ordinary sales discounts of a pricelist do not touch a rental price.
4. **Days are on the clock**: a day ends at the same time the next day, also when the clock changes; a month on the same
   date. An hour is an hour. The clock is the company's (`Time Zone` in the settings), whoever looks.
5. **Overnight periods** count nights, from the pick-up time to the return time the next day.
6. **The server sets the price.** What a screen worked out is worked out again when it is saved. A price typed by hand
   stays, and Update Prices appears when the period changes.
7. **Free** = the pieces there are, minus the most that is away at one moment in the period. Away: confirmed orders, from
   their start minus the preparation time to their end. Returned earlier is free earlier. Too late is away for another 24
   hours. A quotation keeps nothing.
8. **Never the same piece twice.** Confirm, and every later change that takes more, is refused when it does not fit, also
   for two people at the same second. No button to do it anyway: who hires extra pieces adds them to the product.
   A product without a number of pieces is not counted.
9. **Paying online holds the goods**: 30 minutes from the moment of paying, until the start (7 days at most) while a bank transfer
   is under way. Not free any more: the customer is told before paying. Paid and still not free: the order stays a
   quotation and the salesperson gets a to-do; nobody sees an error page.
10. **Pick-up and return are records**, not numbers to type: who, when, how many, which serial numbers. A mistake is
    undone, which stays visible. A screen that was opened before somebody else picked up is refused.
11. **Late costs** are per piece: whole days at the day price and hours at the hour price, hours never more than a day.
    Nothing within the margin of the company. Shown before the return is saved; the user can leave them out. They become a line
    on the order.
12. **Longer after the invoice**: what is invoiced keeps its price, the difference becomes a line of its own. Shorter
    after the invoice changes no amount; the order says so.
13. **Cancel** is refused once something was picked up: return or undo first. An order with a pick-up on it stays. Copy
    gives a quotation without pick-ups and late costs, with the period moved to the future and prices of today.
14. **Stock** (with Inventory): the goods stay the company's. A pick-up moves them to the location At Customers, a
    return back to the warehouse. No sales delivery is made. What is not on the shelf cannot be picked up.
15. **Pieces with a serial number** are chosen by Odoo when the order is confirmed and can be changed until the pick-up. One
    piece covers the whole period: when only parts of two pieces are free it is refused. Another piece at the counter is allowed when it is not promised.
16. **Selling a piece that is promised** is not blocked. Planned deliveries count as away; what does not fit any more
    is marked Short on the order and has a filter.
17. **Website:** the customer picks a period, sees the price and whether it is free, and the server checks both again
    in the cart, before paying. One period per cart. Closed days and a shortest rental per company.
18. **Rights** are those of Sales: a salesperson rents out, a sales manager sets up. What is free counts all orders, also those
    the salesperson may not open.

Not there: deposits, kits, several periods on one order, delivery planning, reminders by mail, damage registration,
several warehouses on one order.
