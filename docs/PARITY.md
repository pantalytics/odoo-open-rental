# Parity with Odoo Enterprise

What the public Odoo 19 documentation says Enterprise's Rental does, against what is here. Source: the pages under
[Rental](https://www.odoo.com/documentation/19.0/applications/sales/rental.html), Pricelists and the shop's Catalog. Nothing
was read of Enterprise itself. `building`: on this branch, not proven yet; `not doing`: with the reason. How each was proven is in
[SCENARIOS.md](SCENARIOS.md).

| Feature | Here | Remark |
|---|---|---|
| Rental order with one period, quotation, confirm, invoice, portal | there | |
| Prices per period, variant and pricelist, the cheapest wins | there | |
| Night with check-in and check-out | there | |
| A fixed price whatever the length (duration 0) | building | |
| Rental prices on the pricelist | building | |
| Update Rental Prices | there | Update Prices |
| Late costs per hour and day, from a margin, on the product or as default | there | |
| Time between two rentals | there | |
| Orders as cards with a panel for the status and the invoice status | building | List, cards and filters are there |
| To Do Today, Late, Pick-up and Return Date | there | |
| Calendar, activities, pivot, graph of orders | partly | Building pivot and graph; the report has them |
| Pick-up and return, also partly, with serial numbers | there | |
| Pick-up and return receipt | there | |
| Deposits | there | Held on an account of its own, not a product by hand |
| Request a signature on a document of your own | not doing | Signing the quotation online is there; other documents belong to Open Sign |
| Delivery orders for a rental (Rental Transfers) | not doing | A pick-up moves the goods itself; two papers for one thing is what a hasty counter forgets. The driver has the Delivery List |
| Several shops, each with its own stock, back at another one | there | A shop is a warehouse; two locations in one warehouse are counted together |
| Kits | not doing | A quotation template with the parts does it; why: [DESIGN](DESIGN.md#on-the-road) |
| Rooms and other places that never leave (services with materials of Planning) | building | |
| Services with people of Planning | building | |
| Tasks, projects and timesheets on a rental order | building | To be looked at: Odoo's own should work |
| Website: period, price, what is free, closed days, shortest rental | there | |
| Website: a calendar that shows what is free | building | |
| Shop: filter on the days one wants to rent | building | |
| Schedule per product and piece | there | |
