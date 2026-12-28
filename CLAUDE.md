# Open Rental

Renting out goods, for Odoo 19 Community. [docs/DESIGN.md](docs/DESIGN.md) is the goal and the decisions; read it first.
One of the open apps, next to Planning, Helpdesk and others.

## Layout

| Path | What |
|---|---|
| `pan_rental/` | The app, without Inventory and without a website |
| `pan_rental_stock/`, `pan_rental_schedule/`, `pan_website_rental/`, `pan_website_rental_stock/` | What it does together with others; each installs itself |
| `pan_rental_timesheet/`, `pan_rental_repair/`, `pan_rental_loyalty/`, `pan_rental_pos/` | The same, with Timesheets, Repairs, coupons and Point of Sale |
| `pan_rental_planning/` | The same, with Open Planning: rooms and people |
| `docs/SCENARIOS.md` | One line per expectation, with how it was run |
| `docs/screens/` | Written by the e2e script with `SHOTS=docs/screens` |
| `tools/` | The checks below |

The timeline is `pan_web_gantt` of odoo-open-planning, and Planning is there too. They are mounted beside this repository, never copied into it.

## Checks

```bash
tools/ci_test.sh                  # Docker; alone, with everything, and with Planning, then a rental and a real uninstall
RUNS=alone tools/ci_test.sh       # pan_rental only; GANTT=/path/to/odoo-open-planning for the other two runs
BASE_REF=origin/main tools/ci_version_bump.sh
ruff check . && ruff format --check .             # the version in .github/workflows/ci.yml
BASE=http://127.0.0.1:8069 DB=rental node tools/e2e/run.cjs   # a running Odoo with demo data, admin/admin in English
```

CI does not run the e2e script: run it by hand.

## Rules

- What is free is worked out in one place, `product.product._pan_get_free`. Whatever takes pieces goes through
  `sale.order._pan_take`, which locks the products first. `test_concurrent.py` proves it with two transactions.
- The server sets prices and decides what fits. What a screen or a visitor sends is only a wish.
- Pick-ups and returns are records of `pan.rental.handover`. Nobody writes them by hand; a mistake is undone.
- Days go by the clock of the company: every calculation with a period goes through `pan_rental/tools.py`.
- `pan_rental` knows nothing about Inventory or the website. It has methods they extend.
- Fields we add to Odoo's models carry the `pan_` prefix.
- Bump `version` in a module's `__manifest__.py` on every change to it.
- New text on the screen: export the `.pot` again and add the Dutch in `nl.po`.
- A scenario stays `todo` until it ran. README.md promises nothing that is not proven there.
- A test proves behaviour: it fails without the change. Never weaken or skip one to get green.
- Nothing in a test or a lab sends real mail.
- A Python file stays under 500 lines.
- English for code, commits and docs. Short, standard Odoo words on the screen. No em-dashes in user-facing text.
  Public repository: no customer names, hosts, personal data or secrets.

## Odoo Enterprise's code

Odoo Enterprise's code is confidential: never open, search, copy, quote or
summarize it, even if you can reach it. That covers `odoo/enterprise`, `+e`
source archives, the files of an Enterprise database or container, and pieces
of it in a chat, issue or search result. The same goes for another vendor's
app for the same job.

Work from Odoo's public documentation (note the page and the date in
`docs/PARITY.md`), Community's code, OCA code within its licence and with
credit, and what users say they need. Names and types of fields in a database
that is migrated are for the migration only.

If you did see some of it: stop, change nothing in this repository, and report
what you saw. Never remove a `Claude-Session` line from a commit.
