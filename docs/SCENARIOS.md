# Scenarios

What the people of three small companies do with this app, and what goes wrong. **T** hires out tools with a serial number, over
a counter. **P** hires out party goods in amounts: 200 chairs, 30 tables. **B** hires out bikes by the hour, on a website. One line
is one expectation somebody can check. `must`: a user leaves over it. The last column says how each was run:

- `todo`: not run yet
- `unit`: an Odoo test; `http`: an Odoo test over HTTP
- `both`: an Odoo test with two transactions at the same moment
- `E01`: the check with that number in tools/e2e/run.cjs, in a browser
- `✗`: does not do what is expected, with the reason

## Prices

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| A01 | T | A drill at 10 a day and 50 a week, 3 days / 6 days / 9 days | 30 / 50 / 90 | must | todo |
| A02 | T | Brings it at 10:00, back at 10:05 the next day | 2 days | must | todo |
| A03 | T | A weekend in which the clock changes | Still 2 days | must | todo |
| A04 | T | From 31 January for a month | Until 28 February, one month | | todo |
| A05 | B | 3 hours at 5 an hour, 12 for half a day | 12, says why | must | todo |
| A06 | P | A regular customer with a pricelist of their own | That price; what the list does not have at the normal price | must | todo |
| A07 | T | The big size costs more | The price that names the variant | must | todo |
| A08 | B | A hut per night, 16:00 to 10:00, 2 nights | 2 nights, not 3 days | | todo |
| A09 | T | Types a price, then changes the period | The price stays, Update Prices shows | must | todo |
| A10 | T | An old screen saves a price of the old period | The server's price for the new period | must | todo |
| A11 | T | Confirms a product without any price | Refused, with the name of the product | must | todo |
| A12 | T | Prices with tax included, a customer without tax | As Odoo does with sales prices | | todo |

## Orders and what is free

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| O01 | T | New order, customer, drill | A period and a price are there at once | must | todo |
| O02 | P | Asks for 150 of 200 chairs while 80 are away | Says 120 are free before confirming; Confirm is refused | must | todo |
| O03 | P | Two orders that do not overlap | Both fit | must | todo |
| O04 | P | Two orders of 80 that both overlap a third but not each other | Counts the most at one moment, not the sum | must | todo |
| O05 | T | Back at 12:00, 2 hours to clean, next pick-up at 13:00 | Not free | must | todo |
| O06 | T | Two people confirm the last drill in the same second | One gets it, the other hears it is taken | must | todo |
| O07 | T | Makes a confirmed order longer, or bigger, over somebody else's | Refused, nothing changed | must | todo |
| O08 | T | Longer after the invoice | A line with the difference | must | todo |
| O09 | T | Two late drills, a new customer now | Not free | must | todo |
| O10 | T | Copies last year's order | New period, prices of today, nothing picked up | must | todo |
| O11 | T | Cancels, sets back to quotation, confirms again | Same amounts; checked again whether it is free | must | todo |
| O12 | P | Sells napkins on the same order | Sold, not rented | must | todo |
| O13 | P | Rents by the dozen | Counted in pieces | | todo |
| O14 | T | A salesperson who sees own orders only | Counts everybody's orders, shows none of them | must | todo |
| O15 | T | Uses a quotation template | Lines are rented, with prices of the period | | todo |
| O16 | T | Two companies in one database | Each counts its own | must | todo |

## Pick-up and return

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| R01 | T | Picks up everything | Two clicks, status Picked-up | must | todo |
| R02 | P | Takes 120 of 200 now, the rest tomorrow | Both visible, both to do | must | todo |
| R03 | P | Brings back 190 of 200 | 10 still away | must | todo |
| R04 | T | Two colleagues pick up the same order | The second is told, nothing is doubled | must | todo |
| R05 | T | Wrong button | Undo; the order is as before | must | todo |
| R06 | T | Back a day and three hours late, 15 a day and 4 an hour | 27 on the order, shown before saving | must | todo |
| R07 | T | Half an hour late, margin an hour | Nothing | must | todo |
| R08 | T | It was back yesterday evening in the box | Another date can be filled in, not a later one | | todo |
| R09 | T | Types 3 back of 2 | Refused | must | todo |
| R10 | T | Cancels with the drill away | Refused, says why | must | todo |
| R11 | T | Lets the customer sign for what was taken | A page with period, pieces, serial numbers | | todo |
| R12 | T | What has to go out and come back today | A list for each, late ones first | must | todo |

## Stock and serial numbers

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| S01 | T | Picks up a drill | One less on the shelf, one At Customers, value unchanged | must | todo |
| S02 | T | Returns it | Back on the shelf it goes to | must | todo |
| S03 | T | Confirms | A serial number is chosen that is free all the time | must | todo |
| S04 | T | Picks up another piece than chosen | Allowed when nobody was promised it | must | todo |
| S05 | T | Picks up a piece that is promised | Refused | must | todo |
| S06 | T | Returns another serial number than was taken | Not possible | must | todo |
| S07 | P | Picks up more than there is on the shelf | Refused, no negative stock | must | todo |
| S08 | P | Goods with a batch number | Says which batch, returns to it | | todo |
| S09 | T | Sells a drill that is promised for rental | The order is marked Short | must | todo |
| S10 | T | Two pieces, each half free | Refused: not one piece for the whole time | must | todo |
| S11 | T | Undo a pick-up or a return | Stock as before | must | todo |
| S12 | T | Sells and rents the same product on one order | The sale gives a delivery, the rental none | must | todo |

## Schedule

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| G01 | T | Opens the schedule | A row per product, also those that are free | must | todo |
| G02 | T | By serial number | A row per piece | must | todo |
| G03 | T | Drags an order to another day | Period and price follow; refused when not free, and it goes back | must | todo |
| G04 | T | Drags over free days | A new order for that product and those days | must | todo |
| G05 | T | Late or short | A warning sign | must | todo |

## Website

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| W01 | B | A visitor picks tomorrow 10:00 to 13:00 | Price and Free, then in the cart with the period | must | todo |
| W02 | B | The last bike, two visitors | The second hears it before paying | must | todo |
| W03 | B | Changes the period in the cart | Prices follow; refused when not free | must | todo |
| W04 | B | A closed day, in the past, shorter than allowed | Refused, says which | must | todo |
| W05 | B | Sends a price or a period of their own to the server | The server's price; the same checks | must | todo |
| W06 | B | Buys a helmet with it | Both in one cart | | todo |
| W07 | B | Paid, and in between the bike was gone | No error page; a to-do for the salesperson | must | todo |
| W08 | B | On a phone | Works at 390 wide | must | todo |

## Around it

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| X01 | T | Uninstalls | Nothing of ours stays; orders stay as sales orders with their amounts | must | todo |
| X02 | T | Works in Dutch | Everything translated | | todo |
| X03 | T | Asks what the drills earned per month | A report by day, product, category | | todo |
| X04 | T | 500 products, 5,000 orders, asks what is free | Within a second | | todo |
| X05 | T | Comes from Enterprise | Every column has a place or a reason | must | todo |
