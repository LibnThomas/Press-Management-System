# Press Management System – Django web edition

This is a web version of the **Press Management** desktop app (C# WinForms + SQL Server, 2018) built for
**Cherupushpam Offset Printers**. Every screen, field and workflow of the original was recovered from
`Press Management.exe` and rebuilt with:

- **Python 3.10+ / Django 5.2**
- **Django REST Framework**: every data operation is an `APIView` under `/api/`
- **PostgreSQL**
- A modern, responsive UI (Django templates + vanilla JavaScript calling the API). It works on desktop, tablet and phone.

## Quick start (macOS)

```bash
cd pressmanagementsystem
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# PostgreSQL (skip if you already have it running)
brew install postgresql@16 && brew services start postgresql@16
createdb press_db

cp .env.example .env          # then edit DB_USER / DB_PASSWORD, MASTER_USERNAME / MASTER_PASSWORD
python manage.py migrate      # also creates the master login (see below)
python manage.py create_admin --username admin   # prompts for a password
python manage.py runserver
```

Open http://127.0.0.1:8000 and log in with the admin account. Create staff from **Employees**.
Each department lands on its own screen:

| Department    | After login                                       |
|---------------|---------------------------------------------------|
| Admin         | Dashboard, all screens, Employees, Settings          |
| Front Office  | Dashboard and all screens except Employees and Settings |
| DTP           | DTP Section                                       |
| Printing      | Printing Section                                  |
| Binding       | Binding Section                                   |

## Master login and modules

`python manage.py migrate` creates one **master login** if there isn't one yet:

- The user name and password come from `MASTER_USERNAME` and `MASTER_PASSWORD` in `.env`
  (nothing is written in the code, and the password is stored encrypted).
- If `MASTER_PASSWORD` is empty, a strong random password is made and printed once in the terminal.
- To change it later: `python manage.py master_password` (add `--username newname` to rename it).

The master login is not an employee: it doesn't appear in **Employees**, Admin can't see, change or delete it,
and it has no restrictions. It is also the only login that can open the Django admin at `/admin/`.

Only the master sees **Master → Modules** in the menu. There every menu item (New Invoice, Paper, Ink, Delivery, …)
can be turned on or off. When a module is off, every other login (Admin included) no longer sees it in the menu,
on the dashboard or in buttons that lead to it, and its pages and data can't be opened, even by typing the address
(the page says "… is turned off"). The master still sees it, marked **Off**. The list of modules and the addresses
each one covers is in `core/modules.py`.

## Global Search

The search box in the top bar (a magnifier button on phones) searches the whole system as you type.
After 3 letters, or any number, the results appear at once, grouped under a title:

| Group | Searched in | A click opens |
|-------|-------------|---------------|
| Pages | every screen's name and common words ("dtp", "bill", "password", "backup") | the screen |
| Customers | name, phone, address, email, GSTIN, the four contact persons | the customer |
| Work Orders, Quotes | job title, customer, phone, description, finish format, inks, paper / supplier of each print section | the order (production staff: the A4 job sheet) |
| Invoices | customer, phone, GSTIN, address, bill lines (item, description, HSN, reference) | the bill |
| Estimates | party name and items | the estimate |
| Paper | supplier name, place, phone, contacts, family, paper, GSM, unit | the paper product |
| Ink, Printing Providers, Materials | name, phone, place, contacts and their own fields | the supplier |
| Paper Selling Price | paper | the price, filled in the form |
| Employees (Admin only) | name, phone, email, department, user name | the employee |

- Every word typed must appear somewhere (any order, any case): "manu a3" finds "Maplitho Manu A3".
  Phone numbers match with or without spaces, and a number also finds the order, bill, estimate,
  customer or supplier with that number. Matching words are highlighted, and a line under the result
  says why it matched when it was not the name (for example "Item: Wedding Cards · HSN 4909").
- Keys: `/` or `Ctrl+K` to start, arrow keys to move, `Enter` to open, `Esc` to close. `Enter` with
  nothing picked (or "See all results") opens `/search/` with up to 50 results per group.
- Each login only gets what it may open, and nothing from a module that is turned off. Production staff
  see their own section and the job sheets of the work orders.
- **Master → Modules → Global Search** turns the whole feature off for every other login (the box, the
  results page and `/api/search/`); the master still sees it, marked as turned off. The code is in
  `core/search.py`.

## Subscription (renewal date)

`python manage.py migrate` sets the first renewal date from `SUBSCRIPTION_EXPIRES=YYYY-MM-DD` in `.env` (read only
once, the first time). Left empty, there is no expiry until the master login sets a date.

| When                                   | What happens                                                                 |
|----------------------------------------|------------------------------------------------------------------------------|
| On or before the renewal date          | Everything works.                                                            |
| Up to 15 days after it (cool-off)      | Everything still works; a banner is shown on every page and a warning pop-up once a day. |
| After the 15 days                      | The system is **locked**: Dashboard, Reports, all print pages, read-only lists (Consult Orders, Quotes, Production Monitor, Invoices, Customers, Suppliers) and the renewal page still open. Adding, changing, deleting, billing, deliveries, production updates and Print Estimate are blocked; their links show a lock and open the renewal pop-up. |

The master login is never locked. The number of cool-off days can be changed with `SUBSCRIPTION_GRACE_DAYS` in `.env`.

The master can hide the Subscription page with **Master → Modules → Subscription**. Then Admins don't see the page and
can't apply renewal codes (the warnings ask them to contact their system provider); only the master login can renew.

**Renewal codes.** Renewing works with a code instead of an internet address:

1. Every system has an **Installation ID** (e.g. `K7QMA-2XF4R`), shown on its Subscription page and in the
   renewal pop-up. The client sends you that ID.
2. On your own system, log in as master, open **Reports & Tools → Subscription → Make a renewal code**, enter the
   client's Installation ID, pick the new expiry date from the calendar and press **Make code**.
   (Or from the terminal: `python manage.py make_renewal_code K7QMA-2XF4R 09/12/2029`.)
3. Send the code (e.g. `ZBGDS-L6W45-KNCV4-CNZTV-TCMZU-Q42HS-SI6U`) to the client. Their Admin pastes it on the
   Subscription page (or in the **Renew now** pop-up) and presses **Apply code**; the expiry date changes at once.

The code is encrypted and signed with `RENEWAL_SECRET` from `.env`, so the date can't be read from it or changed.
A code works only on the system it was made for, and only once. **`RENEWAL_SECRET` must be exactly the same on
your system and on every client's system** — set it once, keep it private, and don't change it (codes made with
another secret are refused). Make one with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

**Setting the date by hand (master):** the same page has a **Set this system's date by hand** box for the master
login (a date, or "No expiry"). Every change — install, renewal code or master — is listed in the page's **History**, which only the master login can see.

## Database backups (master)

**Master → Database Backups** shows the backup folder and every backup in it.

- A full database backup is made automatically for **every month** (`monthly/press_backup_2026-12.dump`) and
  **every year** (`yearly/press_backup_2026.dump`). While the app runs it checks every 15 minutes and makes the
  backup as soon as a new month / year starts. Both can be switched off on that page.
- **Back up now** makes an extra one (`manual/…`).
- **Restore** replaces all business data with the chosen backup. A safety backup of the current data is saved first
  (`before-restore/…`), and the master login, module switches, subscription date, theme and backup settings are
  kept as they are.
- **Download** saves a copy of a backup file on your computer.
- **Back up to this device** makes a fresh backup and saves it straight onto the computer, phone or tablet you
  are using, even if it isn't the one that runs the app (a copy also stays in the backup folder). In Chrome and
  Edge (computers and Android, on the app's https address or localhost) press **Choose folder** once: the folder
  is remembered on that device and every backup is written into it. Safari, Firefox, iPhone and iPad save the
  file in their Downloads folder (iPhone / iPad: Files app › Downloads).

The folder is `backups/` inside the project unless you set `BACKUP_DIR` in `.env` or choose another folder on the
page: type its path, or press **Choose…** and click through the folders of the computer that runs the app (home,
Documents, drives and external disks are listed as starting points). A folder outside the project — for example
on an external drive or a synced folder — is safer. Backups are
PostgreSQL dumps made with `pg_dump` and restored with `pg_restore`. If they aren't on the PATH (e.g. Postgres.app),
set `PG_BIN_DIR` in `.env` to the folder that has them, e.g.
`PG_BIN_DIR=/Applications/Postgres.app/Contents/Versions/latest/bin`. Without them, backups are saved in the app's
own JSON format instead, so a backup is never skipped (the page says so).

If the app isn't always running at the start of a month, also run the check from cron (or launchd):

```bash
# crontab -e   (every day at 10:00)
0 10 * * * cd ~/Documents/Personal/pressmanagementsystem && .venv/bin/python manage.py run_backups
```

`python manage.py run_backups` makes only what is due; add `--now` to make one immediately.

## Theme (master)

**Master → Theme** sets the colours of the whole system for every login and the login page
(Royal Purple, Ocean Blue, Teal, Forest Green, Indigo, Maroon, Sunset Orange, Graphite). Printed invoices,
work orders and estimates keep the company's own colours.

**My colours** (at the top of the page, above the ready-made themes): pick your own menu colour, main colour and second colour (or type a code like `#1e63c4`). Clicking a
colour opens a picker with every colour: a rainbow strip, a shade square for lighter / darker / stronger, 144 ready
colours, the colour code, and a link to the computer's own picker (with its colour dropper). The whole page changes as you pick, so you can try colours before pressing **Use my colours**;
**Undo preview** goes back. Lighter and darker shades are worked out automatically, and text colours switch
between light and dark so buttons, links and the menu stay readable even with very light colours.

## Phones and tablets

Every page works on a phone or tablet without sideways scrolling:

- The side menu folds away behind the ☰ button; the top bar, buttons and pop-ups fit the screen.
- Lists that are wider than the screen (orders, invoices, customers, suppliers, reports, backups…) show one card
  per row with the column names beside the values. Lists that fit stay as tables, and computers keep the tables.
- Bill lines on the billing page and the rows of Print Estimate become cards with labelled boxes.
- The print preview shrinks the A4 page to fit the screen (the printout itself is unchanged).
- Boxes use 16px text on touch screens so phones don't zoom in when you tap them, and buttons are finger-sized.

## My profile and passwords

Click your name in the top right corner for **My Profile**, **Edit Profile**, **Change Password** and **Log out**.
Everyone (including the master login) can change their own name, user name, phone, email and address, and their
own password (the current password is asked first). The department and employee ID can only be changed by an
Admin on the Employees page. Every password box has an eye button to show or hide what was typed.

## Company images

On **Settings → Company Images** an Admin can upload the company logo (PNG, JPG, GIF or WebP, up to 2 MB).
It replaces the built-in logo everywhere: the side menu, the login screen and the printed work orders, invoices
and estimates. A separate browser tab icon can be uploaded too; without one, the logo is used.
**Use original** puts the built-in picture back. The pictures are stored in the database, so they are part of
every backup.

The built-in pictures are in `static/img`: `logo.png` (512 px, made to fit the round frames), `logo.svg`
(the same logo as a drawing, any size), `favicon.png` (tab icon), `apple-touch-icon.png` (the icon a phone
uses for **Add to Home Screen**) and `og-image.png` (1200 × 630, the picture shown when the site's address
is shared on WhatsApp, Facebook, LinkedIn and so on). If you replace any of them, raise
`BUILTIN_IMAGES_VERSION` in `core/models.py` so browsers and phones fetch the new copies. WhatsApp and
Facebook keep a link preview for a while; Facebook's Sharing Debugger can refresh it.

Run the tests with `python manage.py test` (needs the DB user to have `CREATEDB`).

## Project layout

```
config/        settings, page URLs (urls.py) and API URLs (api_urls.py)
core/          counters, company profile, dashboard, reports, subscription (subscription.py, renewal_codes.py),
               database backups (backups.py), themes, master pages, page views, tests
accounts/      employees and login (Employee <-> Django User, hashed passwords)
customers/     customer master
suppliers/     paper (suppliers + products + catalog), ink, printing providers, materials, paper selling prices
orders/        work orders, magazine orders, quotes, DTP/printing/binding work logs, delivery
billing/       GST invoices (CGST/SGST, amount in words, instant "CP" items), payments, estimates
templates/     one template per screen + print layouts (work order, tax invoice, estimate)
static/        app.css (design system), app.js (API client, tables, pop-up confirmations, toasts)
```

## Old screens → new pages

| Desktop form (original)           | Web page                         | Main API endpoints |
|-----------------------------------|----------------------------------|--------------------|
| loginform / loading               | `/login/`                        | `POST /api/auth/login/` |
| admin (Production Controller)     | `/` dashboard + notifications    | `GET /api/dashboard/` |
| customer_details / newcustomer    | `/customers/`, `/customers/new/` | `/api/customers/`, `/api/customers/<id>/` |
| work_order                        | `/orders/new/`, `/orders/<id>/`  | `/api/orders/`, `/api/orders/<id>/`, `/api/orders/lookups/` |
| magazine                          | `/orders/new/?kind=magazine`     | same (sections: cover / inner colour / inner B&W) |
| Quote (+ "mark as quote")         | `/quotes/`, `/orders/new/?quote=1` | `/api/orders/?quotes=1`, PUT `is_quote=false` to place |
| Customer_Register (Copy Order)    | `/orders/copy/`                  | `GET /api/orders/<id>/` |
| delete_order                      | `/orders/delete/`                | `DELETE /api/orders/<id>/` |
| view_work_orders                  | `/orders/list/`                  | `/api/orders/?view=all` |
| inproduction (Work Order Monitor) | `/orders/monitor/?view=…`        | `/api/orders/<id>/progress/`, `/admin-finish/` |
| dtp_Page / print_page / binding_page | `/production/<dtp|printing|binding>/` | `/api/production/<section>/`, `/take/`, `/finish/` |
| delivery                          | `/delivery/`                     | `/api/deliveries/`, `POST /api/deliveries/<id>/` |
| create_bill (Bill Payment)        | `/billing/new/`, `/billing/<no>/`| `/api/invoices/…/items/`, `/save/` |
| bill_view                         | `/billing/invoices/`             | `/api/invoices/` |
| paymentlist                       | `/billing/payments/`             | `POST /api/invoices/<no>/pay/` |
| estimate / estimate_view          | `/billing/estimate/`             | `/api/estimates/` |
| calculator (Print Estimate)       | `/calculator/`                   | `/api/suppliers/paper-prices/` |
| paper, supplier_list_paper        | `/suppliers/paper/`              | `/api/suppliers/paper/` |
| ink, ink_list                     | `/suppliers/ink/`                | `/api/suppliers/ink/` |
| printers, printing_sup            | `/suppliers/printers/`           | `/api/suppliers/printers/` |
| meterials, meterials_list         | `/suppliers/materials/`          | `/api/suppliers/materials/` |
| suplier_list                      | `/suppliers/`                    | `/api/suppliers/summary/` |
| paper_standard_cost               | `/suppliers/paper-prices/`       | `/api/suppliers/paper-prices/` |
| user_reg / employee_details       | `/employees/`                    | `/api/employees/` |
| report_page / invoicereportdate   | `/reports/`                      | `/api/reports/orders/<report>/`, `/api/reports/invoices/` |
| work_order_print / print_bill     | `/print/work-order/<id>/`, `/print/invoice/<no>/` | server-rendered A4 layouts |
| Backup / Restore Data             | `/master/backups/` (master login) | `/api/master/backups/`, `/api/master/backups/restore/` |
| aboutus                           | `/about/`                        | – |

The API is browsable: open any `/api/...` URL in the browser while logged in.

## Order workflow (same as the original)

1. **Work order** is placed: production stages are *Pending*.
2. **DTP** takes the job (order becomes *Processing*) and finishes it. Then **Printing**, then **Binding**.
   Admin or Front Office can use *Finish This Work* in the monitor to complete all three at once.
3. **Delivery** can be partial ("Some Copies Delivered") until the balance is 0.
4. **Billing**: orders with pending payment appear in the customer's bill. Tax = value × tax%, net = value + tax,
   and CGST and SGST are each half of the total tax. *Save* marks the bill as awaiting payment.
5. **Payments**: when you click *Received*, the bill is marked paid. When every stage is finished, the order becomes
   *Finished* (WOS 100%).

## Changes from the desktop version

- **Hashed passwords.** Logins use Django auth. The hard-coded master login in the old app was removed.
- **No SQL injection.** All queries go through the ORM; the old app built SQL by string concatenation.
- **Role-based access.** Permissions are enforced on every API call, not only by hiding buttons.
- **Quotes and orders share one numbering.** Quotes are orders flagged `is_quote`, so placing a quote keeps its number.
- **Normalised data.** Paper suppliers and their products are separate tables. Bills are split into a header (`Invoice`) and lines (`InvoiceItem`).
- **Dates and amounts use real types.** They are proper date and decimal columns instead of text.
- **Delivery history is kept.** Every hand-over is logged, not only the running total.
- **Backups are PostgreSQL dumps.** SQL Server `BACKUP DATABASE` is replaced by monthly / yearly `pg_dump` files that only the master login can restore (see *Database backups*).
- **Editable company details.** The name, GSTIN and bank details printed on invoices are edited in Settings instead of being hard-coded.
