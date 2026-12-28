# Scenarios

What the people of three small companies do with this app, and what goes wrong. **T** hires out tools with a serial number, over
a counter. **P** hires out party goods in amounts: 200 chairs, 30 tables. **B** hires out bikes by the hour, on a website. One line
is one expectation somebody can check. `must`: a user leaves over it. The last column says how each was run:

- `todo`: not run yet; other words say what was looked at
- `unit`: an Odoo test; `http`: an Odoo test over HTTP
- `both`: an Odoo test with two transactions at the same moment
- `E01`: the check with that number in tools/e2e/run.cjs, in a browser; `F01`: in tools/e2e/first.cjs, on an empty database
- `random`: tools/random_run, random days beside a second bookkeeping
- `✗`: does not do what is expected, with the reason

## Prices

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| A01 | T | A drill at 10 a day and 50 a week, 3 days / 6 days / 9 days | 30 / 50 / 90 | must | unit |
| A02 | T | Brings it at 10:00, back at 10:05 the next day | 2 days | must | unit |
| A03 | T | A weekend in which the clock changes | Still 2 days | must | unit |
| A04 | T | From 31 January for a month | Until 28 February, one month | | unit |
| A05 | B | 3 hours at 5 an hour, 12 for half a day | 12, says why | must | unit |
| A06 | P | A regular customer with a pricelist of their own | That price; what the list does not have at the normal price | must | unit |
| A07 | T | The big size costs more | The price that names the variant | must | unit |
| A08 | B | A hut per night, 16:00 to 10:00, 2 nights | 2 nights, not 3 days | | unit |
| A09 | T | Types a price, then changes the period | The price stays, Update Prices shows | must | unit |
| A10 | T | An old screen saves a price of the old period | The server's price for the new period | must | unit |
| A11 | T | Confirms a product without any price | Refused, with the name of the product | must | unit |
| A12 | T | Prices with tax included, a customer without tax | As Odoo does with sales prices | | unit |
| A13 | T | A price is added after the quotation was made | Says so, one click takes it over; not confirmed for nothing | must | unit, F04 |
| A14 | B | A weekend at one price | 3 nights, at any hour; any day of the week | | unit |
| A15 | P | Insurance at 15 whatever the length, for an hour, a day, 400 days | 15 each time; the line says Fixed Price | must | unit |
| A16 | T | A van at 40 a day and 100 at most, for 1, 2 and 3 days | 40, 80, 100 | must | unit |
| A17 | T | A fixed price, longer after the invoice, and back late | Nothing for longer; late costs as always | must | unit |
| A18 | B | A fixed price in the shop | The amount without a period; the day price first when there is one | | http, looked at 1440 and 390 |
| A19 | T | Fills in rental prices on a pricelist, and copies it | The order has them, and so has the copy; a salesperson cannot write them | must | unit, looked at 1440 and 390 |
| A20 | T | Copies a product with a price per variant | Each variant of the copy has its own | | unit |
| A21 | B | A cabin at 90 a night, 10:00 to 10:00 or 15:00 to 11:00 the next day | 90, and the form says 1 night | must | unit, looked at 1440 and 390 |
| A22 | T | Makes a room for rent with Timesheets installed | Its unit is Units, whatever is filled in first | must | unit |
| A23 | B | An order from before the update, on which a night too many was counted: longer after the invoice, another number, an hour later | Every extra night is charged; the price per piece is never lower | must | unit |
| A24 | T | Ticks Rental on an hourly service that is on orders | It stays Hours, there and on the orders | must | unit |

## Orders and what is free

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| O01 | T | New order, customer, drill | A period and a price are there at once | must | unit, E01 |
| O02 | P | Asks for 150 of 200 chairs while 80 are away | Says 120 are free before confirming; Confirm is refused | must | unit, E05 |
| O03 | P | Two orders that do not overlap | Both fit | must | unit |
| O04 | P | Two orders of 80 that both overlap a third but not each other | Counts the most at one moment, not the sum | must | unit |
| O05 | T | Back at 12:00, 2 hours to clean, next pick-up at 13:00 | Not free | must | unit |
| O06 | T | Two people confirm the last drill in the same second | One gets it, the other hears it is taken | must | both |
| O07 | T | Makes a confirmed order longer, or bigger, over somebody else's | Refused, nothing changed | must | unit |
| O08 | T | Longer after the invoice | A line with the difference | must | unit |
| O09 | T | Two late drills, a new customer now | Not free | must | unit |
| O10 | T | Copies last year's order | New period, prices of today, nothing picked up | must | unit |
| O11 | T | Cancels, sets back to quotation, confirms again | Same amounts; checked again whether it is free | must | unit |
| O12 | P | Sells napkins on the same order | Sold, not rented | must | unit |
| O13 | P | Rents by the dozen | Counted in pieces | | unit |
| O14 | T | A salesperson who sees own orders only | Counts everybody's orders, shows none of them | must | unit |
| O15 | T | Uses a quotation template | Lines are rented, with prices of the period | | unit |
| O16 | T | Two companies in one database | Each counts its own | must | unit |
| O17 | P | Not enough free, extra chairs are hired in | An administrator confirms anyway, the order is Short; a salesperson cannot | must | unit, E27 |
| O18 | T | Forgot to fill in how many there are | "There are none", with a button to fill it in | must | unit |
| O19 | T | A period in the past | Says so before Confirm | | unit |
| O20 | T | Rents a product nobody follows in stock from two warehouses | Counted for the whole company, Short finds it | must | unit, random |
| O21 | T | Opens the app | Cards of all orders, a panel with both statuses and how many | must | unit, looked at 1440 and 390 |
| O22 | T | To Do Today | What goes out or comes back today, and what is late | must | unit |
| O23 | T | Pivot and graph of orders | Untaxed amount per month and status | | looked at 1440 |
| O24 | P | Puts a chair that is only rented on a quotation template, as an option | Possible; the customer takes 10 online, with price and deposit; the deposit cannot be taken off | must | unit, http |
| O25 | T | Chooses a product with optional products | The dialog shows prices for the period of the order | must | http, looked at 1440 |
| O26 | T | A quotation with a header and a product page of the PDF Quote Builder | Three pages, the start filled in | | tried in a shell |
| O27 | B | Types chair on a rental order | The chairs for rent first, then the chair protectors | must | unit, looked at 1440 |
| O28 | B | Types -1 or 0 pieces | Below 0 is refused; 0 is named on the form and not confirmed, on a confirmed order it releases | must | unit |
| O29 | B | Clears the return | The form asks for the return, not for a price | must | unit, looked at 1440 |

## Services

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| V01 | B | Rents out a meeting room | No Pick Up; Picked-up from the start and Returned after the end, never late | must | unit |
| V02 | B | The only room twice in the same hours | Refused; free again when the first is over | must | unit |
| V03 | T | Insurance with a drill | Only the drill is picked up; the insurance goes along | must | unit |
| V04 | B | A hotel that checks in, or asks a deposit | Pick Up and Return are there | must | unit |
| V05 | P | Setting up, by the hour, on the order of a tent | A task and the buttons; the hours are invoiced, also of one month; the tent is not picked up by them | must | unit, looked at 1440 |
| V06 | P | Rents out a photographer for a day at 100 who works 8 hours | 100, not 800 | must | unit |
| V07 | P | Moves the return of an order with a task | The task is due then, unless somebody chose a date | | unit |
| V08 | T | Updates with rooms on confirmed orders | They keep their Pick Up and Return, nothing changes; new orders go by the clock | must | tried: upgraded from 19.0.1.3.1, the same six orders before and after in SQL |
| V09 | B | Ticks Pick-up and Return, or sets a deposit, on a room that was rented before | Finished and running orders stay as they are, no credit note; the next order has a pick-up | must | unit |
| V10 | B | Takes the deposit off the product while a guest has paid it | Return and Refund Deposit are still there | must | unit |
| V11 | T | A shared product with a price on a pricelist of another company | Not seen by the first company, not even its amount | must | unit |

## Pick-up and return

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| R01 | T | Picks up everything | Two clicks, status Picked-up | must | unit, E03 |
| R02 | P | Takes 120 of 200 now, the rest tomorrow | Both visible, both to do | must | unit |
| R03 | P | Brings back 190 of 200 | 10 still away | must | unit |
| R04 | T | Two colleagues pick up the same order | The second is told, nothing is doubled | must | unit, both |
| R05 | T | Wrong button | Undo; the order is as before | must | unit |
| R06 | T | Back a day and three hours late, 15 a day and 4 an hour | 27 on the order, shown before saving | must | unit, E06 |
| R07 | T | Half an hour late, margin an hour | Nothing | must | unit |
| R08 | T | It was back yesterday evening in the box | Another date can be filled in, not a later one | | unit |
| R09 | T | Types 3 back of 2 | Refused | must | unit |
| R10 | T | Cancels with the drill away | Refused, says why | must | unit |
| R11 | T | Lets the customer sign for what was taken | A page with period, pieces, serial numbers | | unit |
| R12 | T | What has to go out and come back today | A list for each, late ones first | must | unit, E07 |
| R13 | P | 190 of 200 back, 10 are broken | Lost: a line at the sales price, 10 fewer chairs, Undo restores | must | unit, E26 |
| R14 | T | Undoes a return while the drill is promised again | Done, and says whose order is short | must | unit |
| R15 | T | Undoes the pick-up of a drill that is back and with the next customer | Refused | must | unit, random |
| R16 | T | Inside the margin / after it | Orange, due / red, late | | unit |
| R17 | T | Hundreds of days of all of this, in any order | Money, stock and what is free add up | must | random |
| R18 | T | Rented Products, Pick-ups and Returns and the return on a phone | Product, customer, serial number, Lost and Undo in sight; a row opens the order | must | by a browser at 1440 and 390 |

## Stock and serial numbers

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| S01 | T | Picks up a drill | One less on the shelf, one At Customers, value unchanged | must | unit, E03 |
| S02 | T | Returns it | Back on the shelf it goes to | must | unit, E04 |
| S03 | T | Confirms | A serial number is chosen that is free all the time | must | unit, E02 |
| S04 | T | Picks up another piece than chosen | Allowed when nobody was promised it | must | unit |
| S05 | T | Picks up a piece that is promised | Refused | must | unit |
| S06 | T | Returns another serial number than was taken | Not possible | must | unit |
| S07 | P | Picks up more than there is on the shelf | Refused, no negative stock | must | unit |
| S08 | P | Goods with a batch number | Says which batch, returns to it | | unit |
| S09 | T | Sells a drill that is promised for rental | The order is marked Short | must | unit |
| S10 | T | Two pieces, each half free | Refused: not one piece for the whole time | must | unit |
| S11 | T | Undo a pick-up or a return | Stock as before | must | unit |
| S12 | T | Sells and rents the same product on one order | The sale gives a delivery, the rental none | must | unit |

| S13 | T | Presses Pick Up | The number is there; the list has only pieces that are free until the return, best first, one tap | must | unit, random, E28 |
| S14 | T | The chosen saw is broken or gone | Another free one is filled in | must | unit |
| S15 | T | Scans the number | The number typed or scanned finds that piece, not one that is promised; the camera button is there on a phone | | unit, E29; not with a real camera |
| S16 | T | A saw in repair | Not offered, refused by name, one fewer for today | must | unit |
| S17 | T | 2,000 pieces of one product, 200 orders | The list and the dialog within a second | | 0.2 s |
| S18 | T | One line is back, another of the same product still has to go | The piece that came back is offered | | unit, random |
| S19 | T | Billing opens a sale or a rental | Opens; no serial numbers on it | must | unit |

## Shops and on the road

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| L01 | T | The drill is in the other shop | Says how many are free there; refused here; picked up there after changing one field | must | unit, looked at (1440, 390) |
| L02 | T | Taken in one shop, brought back in the other | Return To; goods, serial number and what is free are there | must | unit, random, looked at (1440, 390) |
| L03 | T | The next customer here counted on that saw | Gets another; is there none, Short, and the user hears whose | must | unit, random |
| L04 | T | Goods go to the other shop with an internal transfer | Counted there once it is done; a promised saw is promised by one shop only | must | unit, random |
| L05 | T | A transfer or a return elsewhere in the same second as a confirmation | One piece, one promise | must | unit: test_concurrent.py, both fail without the lock |
| L06 | T | A company with one warehouse | Nothing new on the screens | must | unit, looked at (1440) |
| L07 | P | Undoes a return in the other shop that is promised there | Done, and says whose order is short | | unit |
| L08 | P | Tomorrow's addresses for the driver | One paper by time, with address, phone and goods | must | unit, looked at (1440) |
| L09 | P | A tent with its poles on one order, without a kit | A template: each part is counted and comes back | | unit |
| L10 | T | Opens the schedule with two shops | Pieces and free of both together | | unit |

## Deposit

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| D01 | T | A saw with a deposit of 50 | A line of its own, no discount, no period price | must | unit, E28 |
| D02 | T | No Deposit Account chosen | The product keeps its deposit; confirming the first order is refused, with a button to the settings | must | unit |
| D03 | T | Posts the invoice | On the liability account, no tax, not in the sales figures | must | unit, random |
| D04 | T | All back | Refund Deposit: a credit note for all of it; held is 0 | must | unit |
| D05 | T | Damage of 20 | 30 goes back, 20 is income with its tax | must | unit, E31 |
| D06 | P | 190 of 200 back, later the rest | Two refunds, to the cent the whole | must | unit, random |
| D07 | T | Two colleagues press it at once, or one presses twice | One credit note | must | unit, both |
| D08 | T | Late, or a piece lost | Taken off the deposit; more than that is an invoice | must | unit |
| D09 | T | Undoes the return | Not refundable any more; after a refund the deposit is asked again | must | unit, random |
| D10 | T | Cancels an order that is invoiced | The whole deposit can go back | must | unit, random |
| D11 | P | Fewer chairs, more chairs, a longer period | The deposit follows the pieces, not the days | must | unit, random |
| D12 | T | The invoice is not paid | The credit note is taken off what is open; nothing held | must | unit |
| D13 | T | Somebody credits the whole invoice by hand | Nothing to refund any more | must | unit, random |
| D14 | T | Two companies, another currency | Each its own account; the amount of the invoice | must | unit, random |
| D15 | T | A salesperson, somebody without sales rights | Makes the draft, cannot post it; refused | must | unit |
| D16 | B | On the website | Per piece on the page, beside the price in the cart, not to be changed there | must | http, E33 |
| D17 | B | A coupon for 10% | Not on the deposit | must | unit |
| D18 | B | Paid online, the money back through the provider | Odoo's own Refund on the payment | | todo: no real provider |
| D19 | T | A down payment of 30%, or of an amount | Of the rental, not of the deposit; what is more than the rental is on the liability account | must | unit |
| D20 | T | Fewer pieces after everything was paid in advance | The last invoice is a credit note, and what is held stays held | must | unit |
| D21 | T | Deletes or changes a deposit line that is on an invoice, by hand or by RPC | Refused; the deposit goes back once | must | unit |
| D22 | T | Changes the amount on the credit note before posting | Refused, says to use Refund Deposit | must | unit |
| D23 | T | Two invoices, none paid, everything back | The credit note goes off both, no money to the customer | must | unit |
| D24 | T | A Dutch and an English colleague | The products Deposit and Rental Costs have both names, whoever is first | | unit |
| D25 | T | Two down payments, or parts paid online one after another | The rental is income once, all that is more is held | must | unit |
| D26 | T | An order that is cancelled after a down payment that took from the deposit | Deposit Held says it; crediting the down payment gives it back | must | unit |
| D27 | B | Tax in the price, rounded over the whole invoice | The cent that is over is on the rental, the deposit account ends at zero | must | unit |
| D28 | T | Opens a rental at the till of Point of Sale, a quotation or confirmed | Refused: take the payment from the sales order; nothing booked, nothing delivered | must | unit, E35 |
| D29 | T | A rental that was open at the till already, or a quotation that became one | Refused when it is paid | must | unit |
| D30 | T | Settles a sales order that is no rental at the till | As without this app | must | unit |
| D31 | T | A rental that the till took before the update | Refunded at the till, and the session closes | | unit |
| D32 | B | Reads the total to a customer before saving | Deposit and Total with Deposit are there, and are what the order becomes | must | unit, looked at 1440 and 390 |
| D33 | B | Sends a quotation with a deposit while there is no Deposit Account | The quotation says so; the customer cannot pay it online, and what was signed gives a to-do Signed, but not confirmed | must | unit |

## Schedule

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| G01 | T | Opens the schedule | A row per product, also those that are free | must | unit, E08 |
| G02 | T | By serial number | A row per piece | must | E24 |
| G03 | T | Drags an order to another day | Period and price follow; refused when not free, and it goes back | must | unit, E10 |
| G04 | T | Drags over free days | A new order for that product and those days | must | unit |
| G05 | T | Late or short | A warning sign | must | unit |
| G06 | T | A colleague moved the bar in the meantime | Not moved over it, the screen refreshes | must | unit |
| G07 | T | A late drill | The bar runs on to now | | unit |
| G08 | T | Drags a confirmed order | A message with the new period and total, and Undo | must | unit, by a browser at 1440 |
| G09 | T | Presses Undo, also after the price list or an invoice | Period, prices, lines, serial number and room as before | must | unit; period and total by a browser |
| G10 | T | Presses Undo when a colleague changed the order, or the drill is with somebody else | Refused, nothing changes | must | unit |
| G11 | T | Fills in 0 pieces on the schedule | Refused | must | unit |

## Website

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| W01 | B | A visitor picks tomorrow 10:00 to 13:00 | Price and Free, then in the cart with the period | must | http, E12 |
| W02 | B | The last bike, two visitors | The second hears it before paying | must | http, E21 |
| W03 | B | Changes the period in the cart | Prices follow; refused when not free | must | http, E16 |
| W04 | B | A closed day, in the past, shorter than allowed | Refused, says which | must | http, E14 |
| W05 | B | Sends a price or a period of their own to the server | The server's price; the same checks | must | http |
| W06 | B | Buys a helmet with it | Both in one cart | | http, E18 |
| W07 | B | Paid, and in between the bike was gone | No error page; a to-do for the salesperson | must | unit |
| W08 | B | On a phone | Works at 390 wide | must | E20 |
| W09 | B | Changes the dates in the cart and presses Checkout at once, on a phone | The new dates are paid | must | E25 |
| W10 | B | Signs the quotation online, and it is gone | No error; a to-do for the salesperson | must | unit |
| W11 | B | Chooses Saturday to Monday in the shop | Only what is for rent and free then, with the price for those days; the page of the bike starts with them | must | http, E60, E62 |
| W12 | B | Opens the calendar of a kayak that is away for a week | Those days struck through, on a phone too; no numbers or orders of others | must | http, E61, E63 |
| W13 | B | Chooses a closed day in the shop, or nonsense in the address | The shop says which day, and hides nothing; nonsense does nothing | must | http |
| W14 | B | The shortest rental is 2 weeks or 1 month | Refused with those words; a day is a day when the clock changes | must | unit |
| W15 | T | Updates with a shortest rental in hours | 48 hours is 2 days, 1.5 hours stays | must | unit |
| W16 | B | Turns Rental Date off in the website editor, and on again | The shop is without it, and with it | | http, by hand in the editor |
| W17 | B | Compares, searches or keeps a bike that is only rented | Its price per hour, never the sales price | must | http; the wishlist looked at |
| W18 | B | A shop with 500 bikes, on chosen days | Within a second | | http: 0.6 s, 0.4 s without days |
| W19 | B | In Arabic and in Dutch | The calendar in that language, from right to left | | looked at 1440 and 390 |
| W20 | B | Chooses Tuesday to Thursday for a room at 100 a night, or Friday to Monday for a cottage at 300 a weekend | 200 and 300, on the card, the page, with other days and in the cart | must | http, E65, E66 |
| W21 | B | A cabin with a price per day and one per night | The cheapest of the two that is free, with its own hours | must | http |
| W22 | B | Opens the calendar of a room of which the nights before and after Wednesday are gone | Wednesday struck through; a day on which one leaves and nobody comes is not | must | http |
| W23 | T | Sends nonsense, objects or very large numbers to the shop | No error of the server; what is no number is 1 | must | http |
| W24 | P | Raises the optional chairs on a quotation online to 60 of 50 | Only 50 available, and the number stays as it was | must | http, E71, E72 |
| W25 | T | Rents a drill that is also sold, in a hurry | Rent stands out, the other button says Buy; the cart says which line is rented, for which days, and which is bought | must | http, E67, E68 |
| W26 | B | Chooses other days in the cart that are not free, and presses Checkout | They stay in the cart and read which days were refused; the fields have the days of the cart again | must | E69, E70 |
| W27 | B | Rents 0 or -3 | Rent is off, and the server refuses it | must | http, E67, E68 |

## Rooms and people of Planning

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| N01 | B | Rents 2 of 6 hotel rooms for the night | Free by day and night, closing days too; the order names the rooms | must | unit, looked at 1440 |
| N02 | B | Another product with the same rooms, on the same or another order | They share the rooms | must | unit |
| N03 | B | A room has a shift, time off or another rental | Not free; at the end of one and the start of the next the preparation time counts | must | unit |
| N04 | B | Rents a photographer at night, on Sunday or while off | Not free | must | unit |
| N05 | B | Two people confirm the last room at once, by two products, or pay for it | One gets it | must | both |
| N06 | B | Confirms 3 rooms, 2 are free | Refused; a sales administrator can, with an open shift for the third | must | unit |
| N07 | B | Moves, lengthens, changes the number, cancels, starts over | The shifts are right each time; another room when the first is taken, never for who is already in it | must | unit |
| N08 | B | Everything is back sooner; Undo | The room is free from then; and taken again | must | unit |
| N09 | P | Gives the shift to another room, or other hours | It stays when the order changes | must | unit |
| N10 | P | Published a photographer, the order changes or is cancelled | No mail by itself; the planners are told to publish | must | unit |
| N11 | P | Copies the week | The rentals are not in it | must | unit |
| N12 | B | Presses Planned on the order | The schedule on those days, only with who has the role | must | looked at 1440 and 390 |
| N13 | B | The rental schedule by Resource | A row per room and person | must | unit, looked at 1440 |
| N14 | V | The website: all rooms are taken for days | Those days are in the list the calendar strikes through, and refused when asked | must | asked the running site by hand, days and offer |
| N15 | B | 100 rooms and 5,000 shifts | Free in 0.2 s, confirming 0.5 s, the website calendar of 3 years 2.4 s | must | measured |
| N16 | B | Puts the number of rooms on 0, and rents them to somebody else | The rooms are free | must | unit |
| N17 | P | Divides a photographer over Ann and Bob, or a guest over two rooms; then the order changes | It stays; what does not fit any more goes, and the planners are told | must | unit |
| N18 | T | Switches Plan Shifts off or on, or uninstalls the module | Off is refused while confirmed rentals are not over; on gives those their shifts; after uninstalling the shifts stay with the order | must | unit; uninstalling by hand |
| N19 | B | Moves an order with rooms that is short to another shop | Goes on: a room belongs to no shop | must | unit |
| N20 | B | The drill is back, the room is not free any more | The filter Short finds the order | must | unit |
| N21 | B | An order without rooms or people | No column Resources | | unit, by a browser at 1440 |

## Around it

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| X01 | T | Uninstalls | Nothing of ours stays; orders stay as sales orders with their amounts | must | tools/ci_test.sh |
| X02 | T | Works in Dutch | Everything translated | | looked at the counter's screens, not the website and the mails |
| X03 | T | Asks what the drills earned per month | A report by day, product, category | | unit |
| X04 | T | 500 products, 5,000 orders, asks what is free | Within a second | | 0.03 s; the filter Short 0.7 s |
| X05 | T | Comes from Enterprise | Every column has a place or a reason | must | [DESIGN](DESIGN.md#coming-from-enterprise) |
| X06 | T | An order on a laptop, 1440 wide, everything installed | Price and amount in sight; Unit when it is not that of the product; Returned, Invoiced, Serial Numbers and Period to choose | must | E34 |
| X07 | T | 100,000 rental lines, opens the Rental Analysis | In about two seconds, a pivot by month and product in about four; every number as before | must | lab: 100,000 rental and 9,686 cost lines, 647,371 days, two companies, PostgreSQL 16, on 4 shared CPUs at load 4 to 7. Totals 3.8 to 4.6 s, now 0.7 to 0.9; per month 3.6 to 6.0, now 0.6 to 0.8; product 4.0 to 4.4, now 0.8 to 0.9; category 3.5 to 5.8, now 0.8; month and product with totals 6.6 to 8.4, now 3.1 to 4.1; list 10.1 to 11.7, now 1.5 to 2.1. JIT no longer runs. Old and new query compared row by row: no difference |
