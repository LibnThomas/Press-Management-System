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
| Admin         | Dashboard, all screens, Employees, Settings & Backup |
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
and it has no restrictions. It is also the only login that can open `/django-admin/`.

Only the master sees **Master → Modules** in the menu. There every menu item (New Invoice, Paper, Ink, Delivery, …)
can be turned on or off. When a module is off, every other login (Admin included) no longer sees it in the menu,
on the dashboard or in buttons that lead to it, and its pages and data can't be opened, even by typing the address
(the page says "… is turned off"). The master still sees it, marked **Off**. The list of modules and the addresses
each one covers is in `core/modules.py`.

## My profile and passwords

Click your name in the top right corner for **My Profile**, **Edit Profile**, **Change Password** and **Log out**.
Everyone (including the master login) can change their own name, user name, phone, email and address, and their
own password (the current password is asked first). The department and employee ID can only be changed by an
Admin on the Employees page. Every password box has an eye button to show or hide what was typed.

## Company images

On **Settings & Backup → Company Images** an Admin can upload the company logo (PNG, JPG, GIF or WebP, up to 2 MB).
It replaces the built-in logo everywhere: the side menu, the login screen and the printed work orders, invoices
and estimates. A separate browser tab icon can be uploaded too; without one, the logo is used.
**Use original** puts the built-in picture back. The pictures are stored in the database, so they are part of
every backup.

Run the tests with `python manage.py test` (needs the DB user to have `CREATEDB`).

## Project layout

```
config/        settings, page URLs (urls.py) and API URLs (api_urls.py)
core/          counters, company profile, dashboard, reports, backup/restore, page views, tests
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
| Backup / Restore Data             | `/settings/`                     | `GET /api/backup/`, `POST /api/restore/` |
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
- **Backup/restore uses JSON.** It replaces SQL Server `BACKUP DATABASE`, so it works on any host.
- **Editable company details.** The name, GSTIN and bank details printed on invoices are edited in Settings instead of being hard-coded.
