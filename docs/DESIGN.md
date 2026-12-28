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
| `pan_rental_repair` | A piece in repair is not free | `pan_rental_stock`, `repair` |
| `pan_website_rental_comparison` | Comparing products shows the rental price | `pan_website_rental`, `website_sale_comparison` |
| `pan_rental_loyalty` | A coupon does not count a deposit | `pan_rental`, `sale_loyalty` |
| `pan_rental_timesheet` | Hours on a rental do not multiply its price; its task is due at the return | `pan_rental`, `sale_timesheet` |
| `pan_rental_pos` | The till does not take the payment of a rental | `pan_rental`, `pos_sale` |
| `pan_rental_planning` | Rooms and people of Open Planning are rented, with a shift per rental | `pan_rental`, `pan_planning_sale` of odoo-open-planning |

All LGPL-3, our own code. OCA's `sale_rental` and `rental_base` were not used: they rent through a separate service
product per item, which a hasty user does not find. `pan_rental_stock` installs itself with Inventory,
`pan_rental_schedule` with the timeline, the last four with Repairs, Coupons, Timesheets and Point of Sale.

## Decisions

1. **A rental is a sales order** with a period. Invoices, portal, signing, payment and mails are Odoo's. Our fields carry `pan_`.
2. **One period per order.** Something for other days is another order. Goods that are sold can be on the same order.
3. **Which price wins.** A price has a period (1 day, 1 week) and may name variants and a pricelist. The order's pricelist
   goes before prices without one, a named variant before prices for all. Of what is left the cheapest total wins, counted
   in whole periods: 9 days at 10 a day or 50 a week is 90, not 2 weeks at 100. Periods are not mixed. The line says which.
   Percentage and discount rules of a pricelist do not touch a rental price.
4. **Days are on the clock**: a day ends at the same time the next day, also when the clock changes; a month on the same
   date. An hour is an hour. The clock is the company's (`Time Zone` in the settings), whoever looks.
5. **Overnight periods** count nights by date: the midnights between pick-up and return on the clock of the company, at
   least 1. Whoever comes at 10:00 or leaves at noon pays no night more. The pick-up and return time of the period are what
   the shop proposes, not what is counted. The order says how many nights it is.
6. **The server sets the price.** What a screen worked out is worked out again when it is saved. A price typed by hand
   stays, and Update Prices appears when the period changes.
7. **Free** = the pieces there are, minus the most that is away at one moment in the period. Away: confirmed orders, from
   their start minus the preparation time to their end. Returned earlier is free earlier. Too late is away for another 24
   hours. A quotation keeps nothing.
8. **Never the same piece twice.** Confirm, and every later change that takes more, is refused when it does not fit, also
   for two people at the same second. A sales administrator can confirm it anyway, after a question: that is written on the
   order and it is Short. Never on the website or by a payment, and a serial number never goes out twice.
   A product without a number of pieces is not counted. Set to zero, there are none.
9. **Paying online holds the goods**: 30 minutes from the moment of paying, until the start (7 days at most) while a bank transfer
   is under way. Not free any more: the customer is told before paying. Paid and still not free: the order stays a
   quotation and the salesperson gets a to-do; nobody sees an error page. The same when the customer signs online.
10. **Pick-up and return are records**, not numbers to type: who, when, how many, which serial numbers. A mistake is
    undone, which stays visible. A screen that was opened before somebody else picked up is refused.
11. **Late costs** are per piece: whole days at the day price and hours at the hour price, hours never more than a day.
    Nothing within the margin of the company. Shown before the return is saved; the user can leave them out. They become a line
    on the order. Until the margin is over an order is due (orange), after it late (red).
12. **Longer after the invoice**: what is invoiced keeps its price, the difference becomes a line of its own. Shorter
    after the invoice changes no amount; the order says so. The same once a part is back: only the pieces that are still away or
    still to come pay for the longer period.
13. **Cancel** is refused once something was picked up: return or undo first. An order with a pick-up on it stays. Copy
    gives a quotation without pick-ups and late costs, with the period moved to the future and prices of today. An order whose product got its first price afterwards is
    confirmed after Update Prices, not for nothing.
14. **Stock** (with Inventory): the goods stay the company's. A pick-up moves them to the location At Customers, a
    return back to the warehouse. No sales delivery is made. What is not on the shelf cannot be picked up.
15. **Pieces with a serial number** are chosen by Odoo when the order is confirmed and can be changed until the pick-up. One
    piece covers the whole period: when only parts of two pieces are free it is refused. Another piece at the counter is allowed when it is not promised. A piece
    that came back can go out again on the same order while others are still to be picked up.
16. **Selling a piece that is promised** is not blocked. Planned deliveries count as away; what does not fit any more
    is marked Short on the order and has a filter.
17. **Website:** the customer picks a period, sees the price and whether it is free, and the server checks both again
    in the cart, before paying. One period per cart. Closed days and a shortest rental per company.
18. **Rights** are those of Sales: a salesperson rents out, a sales manager sets up. What is free counts all orders, also those
    the salesperson may not open.

### Decided while building

19. **Pick-up before the start** is allowed when the goods are free until then. The price stays.
20. **Counted as away late**: a piece that is not back counts as away for 24 hours more, each time it is looked at. Late costs
    count from the minute of the return, in whole minutes and started hours, once the margin is over.
21. **Found again**: a return of goods that Inventory no longer had at customers (somebody counted them away) comes back as an
    inventory gain, so that a return is never refused. Moves carry the time of saving; the date of the return is on our record.
22. **No cost of goods** on a rental invoice: the goods are still the company's. Purchases that are on their way do not count as free.
23. **The schedule**: copying a bar makes a new order. A search for a product shows its row, also when it is free. A late bar
    runs on to now. A bar that somebody else moved in the meantime is not moved over: the screen refreshes.
24. **Website**: the shop's clock counts, not the visitor's. Closed days are about the day of pick-up and of return. Three years
    ahead at most. A rental needs a delivery method, as all goods do in Odoo. Carts that are merged at sign-in take the period of the
    cart they come in. Order Again leaves rentals out. Something that is rented and sold can be in one cart both ways.
25. **A cart keeps nothing** until the customer pays, and a change to the cart drops what was held. The period in the cart is
    saved by itself. Carts are not among the rental orders.
26. **Lost**, also broken or sold, is said at the return, per line. The piece goes off the count, or out of stock with Inventory, and
    becomes a line at the sales price that can be changed. Undo puts it back and takes the line off.
27. **An undone return** may leave somebody else short, because it did happen: the user is told whose order. The pick-up of a
    piece that came back cannot be undone, the return first.
28. **Weekend** is a period of 3 nights, so Friday to Monday at any hour. It does not know which day it is: from Tuesday it
    costs the same.
29. **Prices, periods and hand-overs are written by the app only.** Who may sell cannot change a count of what was picked up,
    a price rule or somebody else's order, also not outside the screens.
30. **Quantities of a pick-up and return** are in the unit of the product, whatever the order was made in. Money on a part of
    a dozen follows Odoo's two decimals: two pieces are 0.17.

### Deposit

31. **A deposit is money held, not income.** An amount per piece on the product, a line of its own on the quotation, the
    order, the website and the invoice: no period, no pricelist, no discount. It is booked on the **Deposit Account** of
    the company, a liability account that somebody chooses once in Settings. Nothing is guessed: without one
    an order with a deposit is not confirmed or invoiced, with the name of what is missing. No tax,
    unless somebody sets it on the product Deposit. Choose an account that allows reconciliation: Odoo then matches what
    came in with what went back, and shows an exchange difference as such.
32. **How many.** The deposit line is for the pieces the customer has or still gets, plus those already refunded, and never
    less than is invoiced. So fewer pieces before the invoice is less deposit, and after it a refund. A longer period
    changes nothing. A sale has no deposit. Taken off a quotation by hand it stays off; Update Prices puts it back.
33. **Refund Deposit** is there once a piece is back, lost, or the order is cancelled, and its deposit is on a posted invoice.
    It makes one draft credit note, Odoo's own: the deposit, less late costs and pieces that do not come back when those are not
    invoiced yet, less what is kept for damage. When the costs are more than the deposit it is an invoice for the rest. What
    is kept is an amount with tax, never more than the deposit, and income on the product Rental Costs.
34. **Never twice.** What can go back is counted from the invoices and credit notes themselves, a draft included, one refund
    at a time. A draft that is cancelled or deleted gives it free again. Undoing a return after the refund asks the deposit
    again. Parts are rounded so that the last one takes exactly what is left. The same when the whole invoice is credited
    with Odoo's own button.
35. **Who.** A salesperson makes the draft, Billing posts it. Deposit Held is what is paid and not back, by posted invoices. An
    unpaid invoice is settled with the credit note first, also when there are several. Another currency: the amount on the invoice, never recalculated.
36. **Paid online**, the deposit is part of the total: paid at once, no amount blocked on a card. It is held in the books
    when the invoice is posted, so turn on Automatic Invoice in the shop. The money goes back by hand: Refund on the
    payment when the provider can do that, or by bank. Refund Deposit never pays by itself.
37. **Reports**: deposits are not in the sales, invoice and rental analysis; what is kept is. They are in the total of the order.
    Coupons and free delivery from an amount do not count them.
38. **A down payment** is of the rental: in percent the deposit is left out, also in the part a customer pays online. Odoo
    itself would book its share of the deposit as income until the last invoice, and forever when the order is cancelled.
    An amount goes to what is left of the rental first; only what is more is booked on the Deposit Account, also when down
    payments have an account of their own. The last invoice settles both. Is there none because the order is cancelled, then
    Deposit Held says what the down payment took, and its credit note gives it back.
39. **A deposit stays known.** What a deposit line is and which rental it belongs to does not change, and it is not deleted while its
    deposit is on an invoice. A credit note of Refund Deposit with an amount changed by hand is not posted: the rest would stay on
    the account with no way back. Cancel it and say in the dialog what is kept.

### Serial numbers at the counter

40. **Pick Up offers pieces that are free until the return**: on the shelf, not away, not promised to another order in that
    time, not in repair. First those chosen for this line, then never rented, then back the longest; pieces of another line of the
    same order last. One chosen piece that is gone is replaced by the best of the others in the dialog. Another piece is
    one tap, or the camera on a phone; a scanner types into the same field.
41. **In repair** is a repair order of ours, confirmed or under repair. Nobody knows when it is done, so the piece counts as
    away for 24 hours more, as what is late: not for today, still for next month. A repair of something a customer owns takes nothing.

### Point of Sale

42. **A rental is not settled at the till**, nor is a down payment on it: "Take the payment from the sales order." Odoo's
    `pos_sale` books the deposit, and its share of a down payment, on the income account; Deposit Held stays zero and Refund
    Deposit never comes. It also delivers the goods to the customer for good, and the pick-up then takes them a second time.
    Doing it right means another account per line in the entry of the session and on the till's invoice, counting what is held
    without an invoice, giving it back at both ends, and no delivery: more than a first version needs. The server refuses it
    twice: when the till opens the order, which the till shows as a message, and when it is paid, for an order that was open
    there already. A rental without a deposit is refused as well, because of the goods. Sales orders are settled as before,
    and what a till took before this module was there is refunded at the till.

### Fixed price, overview, services and quotations

43. **A fixed price** is a period with duration 0: always once, whatever the length. It is a price like the others, so the cheapest
    still wins: alone it is the price, beside a price per day it is the most a rental costs. It is not a start fee on top of the days;
    that is a product of its own on the order. Longer after the invoice then costs nothing more, or up to the fixed price. Late costs
    are separate, per hour and day, as always. The shop shows it without a period, and shows a day price first. By the
    Night with duration 0 is also a fixed price.
44. **Rental Prices on the pricelist** are the same records as on the product. A copy of a pricelist or product takes them along.
45. **The orders open as cards**, newest first, all of them, with the panel Rental Status and Invoice Status. The filter Open is
    no longer on by default: the panel would count Returned as nothing. To Pick Up and To Return are one status each, without a panel.
    To Do Today is what goes out or comes back today, and what is late.
46. **A rented service goes by the clock**, such as a room, a storage unit or an insurance: Reserved until the start, Picked-up until
    the return, then Returned, without a button, and never late. It is delivered from the start. The status moves once an hour. The
    pieces are counted as always. A hotel that checks guests in ticks Pick-up and Return on the product. A deposit always has
    one: it goes back at the return. With a drill on the same order, the drill says how far the order is. Whether a line has a pick-up is
    kept on the line when the order is confirmed: the box or a deposit changes new orders and quotations, never a confirmed one.
47. **Tasks and hours.** A service that is sold on a rental order works as Odoo does it: task, project, buttons, invoiced by the hour
    or milestone. A service that is rented has a price for its period: hours are kept and shown, and never multiply that
    price. Its task is due at the return and moves along until somebody chooses another date.
48. **Hours do not pick anything up.** Enterprise sets the order to Picked-up at a timesheet. Here they do not: preparing a tent the day
    before would say that the customer has it, with the chairs on the same order. Without a hand-over the clock does it.
49. **Quotations.** Templates take products that are only rented. The dialog for variants and optional products shows the price for the
    period of the order. A customer who takes an optional rental online gets its deposit with it, and cannot take the deposit off.
    They cannot choose more than are free: the quotation says how many and stays as it was. When others take them later it can
    still be signed, and the salesperson gets a to-do.
    The PDF Quote Builder works as it is: `pan_rental_start` and `pan_rental_stop` can fill a field.

### The shop by its days

50. **Rental Date in the shop** asks for days, not hours: pick-up and return at 10:00, one day from 10:00 to 17:00, and the
    page of the product starts with that and has the hours. While it is on, only what is for rent, has a price and is free then
    is shown, with the price for those days; goods that are only sold are left out. The days are in the address of the page
    and nowhere else. A closed day or too short: the shop says so and hides nothing. The filter and sorting by price keep looking at
    the sales price, as Odoo searches it in the database.
    What is priced by the night has the pick-up and return time of its period instead, everywhere on the website: a room from
    Tuesday to Thursday is 2 nights, from 16:00 to 10:00. One day chosen is one night. With a price per day and one per night
    both are worked out for the chosen days, and the cheapest that is free wins, with its own hours; at the same price the longest,
    and one day stays a day. The hours are on the page and can be changed; the nights are counted by
    date, so the shop and the counter charge the same.
    Rented and sold: Rent is the main button and the sale is called Buy, less heavy. With days chosen the shop has no cart button on
    such a card. In the cart each of them says Rent, with its days, or Buy.
51. **The calendar** strikes a day through when it has no moment left on which the number asked is free. A day of which only
    a few hours are left can be picked, and the words below say whether the hours fit. The server gives a list of days and
    nothing else: no numbers, no hours, no orders. By the night it is a day on which nobody can come or leave: the night before
    and the night after are both gone. It is Odoo's own date picker; with a keyboard the date is typed.
52. **The price of what is only rented** is that of its shortest period, wherever the shop shows a price: cards, search,
    wishlist, comparison, search engines. Without a rental price there is Contact Us, never the sales price. It is not in the
    product feed for Google, which has no price per day.
53. **The shortest rental** keeps its unit, and days, weeks and months go by the clock on the wall; what is only rented
    by the night counts nights, so that 1 day is 1 night. Hours at which the shop
    is open are not there: they need a time per day of the week, and holidays, and then belong to the counter as well.

### Shops

54. **A shop is a warehouse.** With Inventory an order takes from its warehouse and is counted there. It is on by itself with
    a second warehouse in the company; nothing to set, and with one warehouse the screens are as before. Two locations
    in one warehouse are one shop: counted together, picked up where the goods lie.
55. **Not free here** says how many are free in each other shop, on the order. Then: change the warehouse of the order, or move
    the goods with Odoo's internal transfer. Until that transfer is done they are free in neither shop. The warehouse
    changes until the pick-up, and is checked again; while something is away it does not. With a delivery of sold goods
    it is refused: cancel, set to quotation, choose the warehouse and confirm again.
56. **Return To** is chosen at the return: the Default Warehouse of the user when it is filled in, otherwise where the order is
    from. The goods and the serial number are there from then on, and free there.
57. **A serial number is promised by the shop where it is.** Does it arrive in another shop, by a return or a transfer, then the
    orders that counted on it get another piece; is there none, then they are Short, and at a return the user is told whose.
    The same for a piece that does not come back at all. Return, transfer and confirming hold the same lock.
58. **All shops together** are on the schedule: bars, pieces and what is free. A new order drawn there takes from the user's
    warehouse and says what is free in it. The website takes from the warehouse of the website, or the default one. What Inventory
    does not follow has no place: it is counted for the whole company.

### On the road

59. **The Delivery List** is a paper, not a delivery order: select orders, for example of To Pick Up and To Return, and print. By day and
    time what to bring and to collect, with address, phone, pieces and serial numbers. The address is the Delivery Address of
    the order (Customer Addresses in the settings). Bringing it is a pick-up as any other. Who drives which route is not planned.
60. **No kits.** One tent with 8 poles asks more than a count: serial numbers per part of a line, parts that come back without
    the rest, a bill of materials that changes while the goods are away, and one number of free pieces for a part that is
    rented alone and in three kits. All of the counting, the lock and both dialogs would have to work per part. Instead: a
    quotation template with the parts, one with the price and the others with a rental price of 0. Every part is then counted and
    comes back by itself. A product with a kit bill of materials that is tracked in stock has no pieces and is not
    confirmed; one that is not tracked rents by the number typed on it, and its parts do not move.

### Rooms and people of Planning

61. **How many there are** is how many materials and people have the planning role of the product, for a rented service with
    Plan Shifts. Nobody types that number. Free is who is free the whole period: no other rental, shift or time off, with
    the preparation time before it. People also need working hours in it; a room does not, nor does a closing day of the
    company close it. Two products with one role share the rooms, also on one order.
62. **Confirming gives a shift** per room or person for the period of the order, chosen by Auto Plan. When it does not fit, it is a
    rental that is not free: refused, or by a sales administrator confirmed as Short with an open shift for what is missing.
    A quotation that is being paid online holds a number, not a certain room, and has no shift yet.
63. **A room is published at once, a person is a draft.** Publishing sends people a mail, and that is for the planner to press. When
    the order changes for somebody who was told, the planners get a notification and the change goes out with the next Publish.
64. **The shift always follows the order**: another period, more, fewer, cancelled, back sooner. There is no setting on the role
    to turn that off. Who has the rental keeps it when still free, else somebody else gets it; not once it
    has started, then it is refused. While a part is still out nothing is freed: nobody knows which came back.
    **Plan Shifts, Rental and the role stay on while there are confirmed rentals that are not over.** Without them the rooms
    are no longer counted, and the guests are still to come. So nobody loses a room by a click. The product can get another
    role, and who wants to stop renting it archives it. Switched on, rentals that were already confirmed get their shifts at
    once, with an open shift for what does not fit. Is this module uninstalled, then the shifts stay as ordinary shifts of the
    order, because the rooms are still rented: nothing moves them any more, and when the order is cancelled Planning tells the
    planners.
65. **What a planner changes stays.** Somebody else: the order shows who, with or without the role. Other hours: they stay when
    the rental gets longer and move along when it starts at another moment. The customer keeps the room for the
    whole period of the order, whatever its shift says; a person is free outside their shift. An order never follows a shift.
    A planner can divide one photographer over two people, or one room over two: choose the same order line on a new shift. That
    stays too. Does a part not fit any more after a change, then it goes, or one person gets all of it, and the planners are
    told to look. What a planner adds is only taken away when the number becomes 0.
66. **Two at once**: the rooms and people of the role are locked besides the guard of the product, because another product or Auto
    Plan can take the same room. A copied week leaves rentals out, and a copied shift belongs to no order.

### Reports

67. **The Rental Analysis stays a query, nothing is stored for it.** One row per order line and day, worked out when somebody
    asks. It is written so that PostgreSQL does not guess 1,000 days per line: then it compiled every query (JIT), which took longer
    than the query. Days and amounts stored on the order line would be faster still, but they change with the time zone of the
    company, the rate and the unit, and every import would have to fill them.

### In a hurry at the counter

68. **The deposit is said before saving.** Saving makes its line; until then the form shows Deposit and Total with Deposit
    under the total. A missing Deposit Account does not refuse the product, which would lose what was typed: the first order
    with a deposit is refused when it is confirmed, with a button to the settings for who may open them. The quotation says so
    before it is sent, and a customer cannot pay it online until there is one.
69. **What is rented goes first** where somebody adds a product to a rental order, also before a favorite. What is sold is still
    there, under it.
70. **A rented service counts in Units.** Timesheets makes the unit of a service Hours, and 2 would be two rooms. Ticking Rental
    makes it Units; somebody can still choose another unit after that. A product that is on an order already keeps its unit:
    10 hours that are sold are not 10 units.
71. **More than 0.** A rental line is never below 0. With 0 a quotation says so and is not confirmed, except for what a customer
    may add. On a confirmed order 0 releases the line.

74. **A confirmed price is agreed.** Another number, or an hour later on the same day, does not change it, and a longer rental never
    lowers it, also not for orders from when nights were counted in another way or when the price list was different. Made
    shorter it is what the shorter period costs now. After the invoice, longer costs the difference between the two
    periods, both counted now. Update Prices, or an invoice that is credited, works it out again.

### Undo on the schedule

72. **A drag says what it did, and Undo puts back exactly that**: the period, every price as it was, also one typed by hand or
    from an older price list, the line for a longer rental, the serial numbers, rooms and people. All of it or nothing: it is
    refused when anybody changed the order since, or when the goods are promised to somebody else by now. The state
    before goes to the browser and back with our signature, for the user who dragged, for one hour; nothing is stored.
73. **Lost** is the one word for what does not come back: at the return, in the history, the report and on the invoice.

Not there: kits, several periods on one order, planning of routes, reminders by mail, photos of damage, a deposit blocked on a card instead of paid,
paying a rental at the till, goods from two warehouses on one order, opening hours on the website, choosing other serial numbers to make an order fit.

## Coming from Enterprise

Read from the column names of a test database, never from code. Migrate fills these; nothing here imports by itself.

| Enterprise | Here |
|---|---|
| `product.template.rent_ok`, `extra_hourly`, `extra_daily`, `preparation_time` | `pan_rent_ok`, `pan_late_price_hour`, `pan_late_price_day`, `pan_preparation_hours` |
| `sale.temporal.recurrence` | `pan.rental.period`; a year becomes a period with that unit. Duration 0 stays 0, a fixed price; by the night it becomes at least 1, or a night would cost the same as a week |
| `product.pricing` | `pan.rental.price`: product, variants, pricelist, period, price. A currency other than the pricelist's or the company's has no place: convert the price |
| `sale.order.is_rental_order`, `rental_start_date`, `rental_return_date` | `pan_is_rental`, `pan_rental_start`, `pan_rental_stop` |
| `sale.order.rental_status`, `next_action_date` | Computed here from the pick-ups and returns |
| A rented service with pick-ups in Enterprise | `product.template.pan_service_pickup` on when new orders should go on by hand; off, they go by the clock |
| No column: whether a rented line is picked up and returned | `sale.order.line.pan_has_pickup`, on every rented line that is confirmed or cancelled. On for goods, for a service that was picked up or has a deposit, and for one that has to be picked up by hand; off for a service that goes by the clock. Empty counts as off. A quotation needs nothing, it is set at Confirm |
| `sale.order.line.is_rental`, `reserved_lot_ids` | `pan_is_rental`, `pan_lot_ids` |
| `sale.order.line.qty_delivered`, `qty_returned`, `pickedup_lot_ids`, `returned_lot_ids` | A `pan.rental.handover` per line, per piece when there are serial numbers; without the exact moment, take the start and the return of the order. `warehouse_id`: the one of the order |
| `sale.order.line.reservation_begin` | Computed here: the start minus the preparation time |
| `res.company.extra_hour`, `extra_day`, `min_extra_hour`, `extra_product`, `padding_time` | `pan_late_price_hour`, `pan_late_price_day`, `pan_late_margin_hours`, `pan_rental_cost_product_id`, `pan_preparation_hours` |
| `res.company.rental_loc_id` | `pan_rental_location_id`; the stock that lies there stays there |
| `res.company.renting_forbidden_mon` to `_sun` | `pan_closed_mon` to `pan_closed_sun` |
| `res.company.renting_minimal_time_duration`, `_unit` | `pan_rental_min_duration`, `pan_rental_min_unit` (`hour`, `day`, `week`, `month`) |
| `planning.slot` of a rental line | A `pan.planning.shift` with `sale_line_id`. `pan_rental_start` and `pan_rental_stop` are the period of the order it was made for. `sale.order.line.pan_resource_ids` is computed from the shifts. Without shifts, installing the module makes them for confirmed orders that are not over |
| The setting on the role that keeps shifts and rentals the same | No place: here they always are |
| `website.tz` | `pan_rental_tz` of the company; two websites of one company with two clocks have no place |
| `group_rental_stock_picking` | No place: rentals here never make a delivery order. Finish or cancel those that are open first |
| `rental.order.wizard`, `sale.rental.report` | No data: a dialog and a report |
