"""End-to-end API tests covering the main workflows of the original desktop app."""
import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Employee
from billing.models import Invoice
from core.api_utils import amount_in_words
from customers.models import Customer
from orders.models import Order


def make_employee(username, department, password="pass1234"):
    user = get_user_model().objects.create_user(username=username, password=password)
    return Employee.objects.create(user=user, name=username.title(), department=department)


class PressWorkflowTests(TestCase):
    def setUp(self):
        self.admin = make_employee("boss", "Admin")
        self.dtp = make_employee("dina", "DTP")
        self.printer = make_employee("pran", "Printing")
        self.binder = make_employee("binu", "Binding")
        self.office = make_employee("fiona", "Front Office")
        self.client = APIClient()

    def login(self, username):
        self.client.logout()
        r = self.client.post("/api/auth/login/", {"username": username, "password": "pass1234"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def create_customer(self):
        r = self.client.post("/api/customers/", {"name": "St. Mary's School", "phone": "9876543210",
                                                 "address": "Aluva", "gstin": "32ABCDE1234F1Z5"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def create_order(self, customer, **extra):
        data = {
            "customer": customer["id"], "customer_name": customer["name"], "job_title": "Annual Report",
            "copies": 500, "rate": "12.50", "total": "6250", "delivery_date": str(timezone.localdate()),
            "inks": "4+4", "operations": ["DTP", "Perfect Binding"],
            "sections": [{"section": "main", "paper": "Maplitho 70", "paper_family": "Maplitho", "sheets": "250",
                          "plates": "1 Set", "work_turn": "Yes"}],
        }
        data.update(extra)
        r = self.client.post("/api/orders/", data, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    # ------------------------------------------------------------------
    def test_login_redirects_by_department(self):
        self.assertEqual(self.login("boss")["home_url"], "/")
        self.assertEqual(self.login("dina")["home_url"], "/production/dtp/")
        self.assertEqual(self.login("binu")["home_url"], "/production/binding/")
        r = self.client.post("/api/auth/login/", {"username": "boss", "password": "wrong"}, format="json")
        self.assertEqual(r.status_code, 401)

    def test_permissions(self):
        self.login("dina")
        self.assertEqual(self.client.get("/api/customers/").status_code, 403)
        self.assertEqual(self.client.get("/api/production/dtp/").status_code, 200)
        self.assertEqual(self.client.get("/api/production/printing/").status_code, 403)
        self.login("fiona")
        self.assertEqual(self.client.get("/api/customers/").status_code, 200)
        self.assertEqual(self.client.get("/api/employees/").status_code, 403)  # employees are admin-only
        self.login("boss")
        self.assertEqual(self.client.get("/api/employees/").status_code, 200)

    def test_customer_ids_are_sequential_and_previewed(self):
        self.login("fiona")
        nxt = self.client.get("/api/customers/next-id/").json()["next_code"]
        c = self.create_customer()
        self.assertEqual(c["code"], nxt)
        self.assertRegex(c["code"], r"^CUS-\d{4}$")
        n = int(nxt.split("-")[1])
        self.assertEqual(self.client.get("/api/customers/next-id/").json()["next_code"], f"CUS-{n + 1:04d}")
        self.assertEqual(len(self.client.get("/api/customers/?search=mary").json()), 1)

    def test_full_order_lifecycle(self):
        self.login("fiona")
        customer = self.create_customer()
        order = self.create_order(customer)
        oid = order["id"]
        self.assertEqual(order["status"], "pending")
        self.assertEqual(len(order["sections"]), 1)

        # DTP takes and finishes the job
        self.login("dina")
        waiting = self.client.get("/api/production/dtp/").json()["waiting"]
        self.assertEqual([w["id"] for w in waiting], [oid])
        self.assertEqual(self.client.post("/api/production/dtp/take/", {"order_id": oid}, format="json").status_code, 200)
        self.assertEqual(Order.objects.get(pk=oid).status, "processing")
        self.assertEqual(self.client.post("/api/production/dtp/take/", {"order_id": oid}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/production/dtp/finish/", {"order_id": oid}, format="json").status_code, 200)

        # printing, then binding
        for user, section in (("pran", "printing"), ("binu", "binding")):
            self.login(user)
            self.assertIn(oid, [w["id"] for w in self.client.get(f"/api/production/{section}/").json()["waiting"]])
            self.client.post(f"/api/production/{section}/take/", {"order_id": oid}, format="json")
            r = self.client.post(f"/api/production/{section}/finish/", {"order_id": oid}, format="json")
            self.assertEqual(r.status_code, 200, r.content)

        # partial then full delivery
        self.login("fiona")
        self.assertIn(oid, [o["id"] for o in self.client.get("/api/deliveries/").json()])
        r = self.client.post(f"/api/deliveries/{oid}/", {"copies": 200}, format="json")
        self.assertEqual(r.json()["delivery"]["balance_copies"], 300)
        self.assertEqual(Order.objects.get(pk=oid).delivery_status, "partial")
        self.assertEqual(self.client.post(f"/api/deliveries/{oid}/", {"copies": 400}, format="json").status_code, 400)
        self.client.post(f"/api/deliveries/{oid}/", {"copies": 300}, format="json")
        self.assertEqual(Order.objects.get(pk=oid).delivery_status, "finished")
        report = self.client.get("/api/orders/?view=delivered_not_billed").json()["results"]
        self.assertEqual([o["id"] for o in report], [oid])

        # billing with 18% GST
        billable = self.client.get(f"/api/invoices/billable-orders/?customer={customer['id']}").json()
        self.assertEqual([b["id"] for b in billable], [oid])
        inv = self.client.post("/api/invoices/", {"customer": customer["id"]}, format="json").json()
        r = self.client.post(f"/api/invoices/{inv['number']}/items/", {
            "order": oid, "item_name": "Annual Report", "hsn_code": "4901", "quantity": 500, "rate": "12.50",
            "value": "6250", "tax_percent": "18"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        data = r.json()["invoice"]
        self.assertEqual(Decimal(str(data["total"])), Decimal("7375"))
        self.assertEqual(Decimal(str(data["cgst"])), Decimal("562.50"))
        self.assertEqual(data["amount_in_words"], "SEVEN THOUSAND THREE HUNDRED AND SEVENTY FIVE RUPEES ONLY")
        self.assertEqual(self.client.get(f"/api/invoices/billable-orders/?customer={customer['id']}").json(), [])

        # instant item without an order
        r = self.client.post(f"/api/invoices/{inv['number']}/items/", {
            "instant": True, "item_name": "Visiting cards", "hsn_code": "4911", "quantity": 100, "rate": 2,
            "value": 200, "tax_percent": 12}, format="json")
        self.assertTrue(r.json()["invoice"]["items"][1]["reference"].startswith("CP"))

        self.assertEqual(self.client.post(f"/api/invoices/{inv['number']}/save/").json()["invoice"]["status"], "pending")
        self.client.post(f"/api/invoices/{inv['number']}/pay/")
        order = Order.objects.get(pk=oid)
        self.assertEqual(order.payment_status, "finished")
        self.assertEqual(order.status, "finished")  # all stages finished -> WOS 100%
        self.assertEqual(Invoice.objects.get(pk=inv["number"]).status, "paid")
        self.assertEqual(self.client.get(f"/print/invoice/{inv['number']}/").status_code, 200)
        self.assertEqual(self.client.get(f"/print/work-order/{oid}/").status_code, 200)

    def test_quote_then_place_order(self):
        self.login("fiona")
        customer = self.create_customer()
        quote = self.create_order(customer, is_quote=True, kind="magazine", sections=[
            {"section": "cover", "paper": "Art 300"}, {"section": "inner_bw", "paper": "Maplitho 70"}])
        self.assertTrue(quote["is_quote"])
        self.assertEqual({s["section"] for s in quote["sections"]}, {"cover", "inner_colour", "inner_bw"})
        self.assertEqual(self.client.get("/api/orders/?view=all").json()["results"], [])
        self.assertEqual(len(self.client.get("/api/orders/?quotes=1").json()["results"]), 1)
        data = self.client.get(f"/api/orders/{quote['id']}/").json()
        data["is_quote"] = False
        r = self.client.put(f"/api/orders/{quote['id']}/", data, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["is_quote"])
        data["is_quote"] = True
        self.assertEqual(self.client.put(f"/api/orders/{quote['id']}/", data, format="json").status_code, 400)

    def test_admin_finish_and_delete(self):
        self.login("fiona")
        customer = self.create_customer()
        order = self.create_order(customer)
        r = self.client.post(f"/api/orders/{order['id']}/admin-finish/")
        self.assertEqual(r.status_code, 200)
        o = Order.objects.get(pk=order["id"])
        self.assertEqual((o.status, o.binding_status), ("admin", "finished"))
        self.assertEqual(self.client.delete(f"/api/orders/{order['id']}/").status_code, 200)
        self.assertFalse(Order.objects.exists())

    def test_dashboard_notifications(self):
        self.login("fiona")
        customer = self.create_customer()
        self.create_order(customer, delivery_date=str(timezone.localdate() - timedelta(days=2)))
        self.create_order(customer)
        n = self.client.get("/api/dashboard/").json()["notifications"]
        self.assertEqual((n["exceeded"], n["today"], n["total"]), (1, 1, 2))

    def test_suppliers_and_paper_prices(self):
        self.login("fiona")
        r = self.client.post("/api/suppliers/paper/", {"supplier": {"name": "Paper House", "phone": "123"},
                                                      "family": "Maplitho", "paper": "18x23", "gsm": "70",
                                                      "cost": "4.50"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        sup = r.json()["supplier"]["id"]
        r = self.client.post("/api/suppliers/paper/", {"supplier_id": sup, "family": "Art", "paper": "20x30"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(self.client.get("/api/suppliers/paper/?family=Art").json()), 1)
        self.assertIn("Maplitho", self.client.get("/api/suppliers/paper/catalog/").json()["families"])
        self.client.post("/api/suppliers/paper-prices/", {"paper": "18x23", "rate": "3"}, format="json")
        self.client.post("/api/suppliers/paper-prices/", {"paper": "18x23", "rate": "3.25"}, format="json")
        prices = self.client.get("/api/suppliers/paper-prices/").json()
        self.assertEqual(len(prices), 1)
        self.assertEqual(Decimal(str(prices[0]["rate"])), Decimal("3.25"))
        r = self.client.post("/api/suppliers/printers/", {"name": "Offset Co", "rate1_single": "450", "rate1_double": "600"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(self.client.get("/api/suppliers/summary/").json()["paper"]), 1)

    def test_every_supplier_list_row_can_be_deleted(self):
        self.login("fiona")
        r = self.client.post("/api/suppliers/paper/", {"supplier": {"name": "Paper House"}, "family": "Maplitho",
                                                      "paper": "18x23", "gsm": "70"}, format="json")
        sup, product = r.json()["supplier"]["id"], r.json()["id"]
        self.client.post("/api/suppliers/paper/", {"supplier_id": sup, "family": "Art", "paper": "20x30"}, format="json")
        summary = self.client.get("/api/suppliers/summary/").json()
        self.assertEqual(summary["paper"][0]["products_count"], 2)  # shown in the delete warning
        # one paper product: the supplier stays
        self.assertEqual(self.client.delete(f"/api/suppliers/paper/{product}/").status_code, 200)
        self.assertEqual(len(self.client.get("/api/suppliers/paper/").json()), 1)
        # the supplier: its other products go with it
        self.assertEqual(self.client.delete(f"/api/suppliers/paper/suppliers/{sup}/").status_code, 200)
        self.assertEqual(self.client.get("/api/suppliers/paper/").json(), [])
        for url, data in (("/api/suppliers/ink/", {"name": "Ink Co"}), ("/api/suppliers/printers/", {"name": "Offset Co"}),
                          ("/api/suppliers/materials/", {"name": "Glue Co"})):
            new_id = self.client.post(url, data, format="json").json()["id"]
            self.assertEqual(self.client.delete(f"{url}{new_id}/").status_code, 200, url)
            self.assertEqual(self.client.get(url).json(), [], url)
            self.assertEqual(self.client.delete(f"{url}{new_id}/").status_code, 404, url)
        price = self.client.post("/api/suppliers/paper-prices/", {"paper": "18x23", "rate": "3"}, format="json").json()["id"]
        self.assertEqual(self.client.delete(f"/api/suppliers/paper-prices/{price}/").status_code, 200)
        # production staff can't delete suppliers
        ink = self.client.post("/api/suppliers/ink/", {"name": "Ink Two"}, format="json").json()["id"]
        self.login("dina")
        self.assertEqual(self.client.delete(f"/api/suppliers/ink/{ink}/").status_code, 403)

    def test_employee_management(self):
        self.login("boss")
        r = self.client.post("/api/employees/", {"name": "New Guy", "department": "DTP", "username": "newguy",
                                                  "password": "secret1"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.post("/api/employees/", {"name": "Dup", "department": "DTP", "username": "NEWGUY",
                                                  "password": "x1234"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.post("/api/auth/login/", {"username": "newguy", "password": "secret1"},
                                          format="json").status_code, 200)

    def test_settings_page_has_no_backup_or_restore(self):
        # backups live on the master login's Database Backups page only
        self.login("boss")
        page = self.client.get("/settings/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Backup Data")
        self.assertNotContains(page, "Restore Data")
        self.assertEqual(self.client.get("/api/backup/").status_code, 404)
        self.assertEqual(self.client.post("/api/restore/", {}).status_code, 404)

    def test_bill_lines_are_edited_in_place(self):
        self.login("boss")
        cust = self.create_customer()
        o1 = self.create_order(cust)
        o2 = self.create_order(cust, job_title="Letter Heads")
        inv = self.client.post("/api/invoices/", {"customer": cust["id"], "customer_name": cust["name"]}, format="json").json()
        line = {"order": o1["id"], "item_name": "Annual Report", "description": "for reference", "hsn_code": "4901",
                "quantity": "500", "rate": "12.5", "value": "6250", "tax_percent": "12"}
        r = self.client.post(f"/api/invoices/{inv['number']}/items/", line, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        item_id = r.json()["item_id"]
        # change the quantity in the table: the same line is updated
        r = self.client.put(f"/api/invoices/{inv['number']}/items/{item_id}/", dict(line, quantity="600", value="7500"), format="json")
        self.assertEqual(r.status_code, 200, r.content)
        items = r.json()["invoice"]["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(Decimal(items[0]["net_amount"]), Decimal("8400"))
        # move the line to another order: the first order goes back to billing
        r = self.client.put(f"/api/invoices/{inv['number']}/items/{item_id}/", dict(line, order=o2["id"]), format="json")
        self.assertEqual(r.status_code, 200, r.content)
        billable = [o["id"] for o in self.client.get(f"/api/invoices/billable-orders/?customer={cust['id']}").json()]
        self.assertIn(o1["id"], billable)
        self.assertNotIn(o2["id"], billable)
        # turn it into an instant item
        r = self.client.put(f"/api/invoices/{inv['number']}/items/{item_id}/", dict(line, instant=True), format="json")
        self.assertTrue(r.json()["invoice"]["items"][0]["reference"].startswith("CP"))
        # the description is kept for the screen but not printed
        self.assertNotIn("for reference", self.client.get(f"/print/invoice/{inv['number']}/").content.decode())
        # the chosen copy type is ticked on the print; nothing is ticked until one is chosen
        page = self.client.get(f"/print/invoice/{inv['number']}/?copy=duplicate").content.decode()
        self.assertIn('class="box on" data-copy="duplicate"', page)
        self.assertNotIn('class="box on"', self.client.get(f"/print/invoice/{inv['number']}/").content.decode())
        self.assertNotIn('class="box on"', self.client.get(f"/print/invoice/{inv['number']}/?copy=bogus").content.decode())

    def test_amount_in_words(self):
        self.assertEqual(amount_in_words(0), "ZERO")
        self.assertEqual(amount_in_words(125000), "ONE LAKH TWENTY FIVE THOUSAND")
        self.assertEqual(amount_in_words(101), "ONE HUNDRED AND ONE")

    def test_pages_render(self):
        self.login("boss")
        for url in ["/", "/customers/", "/customers/new/", "/orders/new/", "/orders/new/?kind=magazine",
                    "/orders/monitor/", "/orders/list/", "/orders/copy/", "/orders/delete/", "/quotes/",
                    "/production/dtp/", "/delivery/", "/billing/new/", "/billing/invoices/", "/billing/payments/",
                    "/billing/estimate/", "/calculator/", "/suppliers/", "/suppliers/paper/", "/suppliers/paper/new/",
                    "/suppliers/ink/", "/suppliers/ink/new/", "/suppliers/printers/", "/suppliers/printers/new/",
                    "/suppliers/materials/", "/suppliers/materials/new/", "/suppliers/paper-prices/",
                    "/employees/", "/employees/new/", "/reports/", "/reports/orders/pending_works/",
                    "/reports/invoices/", "/settings/", "/about/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.login("dina")
        self.assertEqual(self.client.get("/").status_code, 302)  # redirected to the DTP section
        self.assertEqual(self.client.get("/production/dtp/").status_code, 200)


class MasterModuleTests(TestCase):
    """The master login (made by migrate) turns modules on/off; nobody else can."""

    def setUp(self):
        from accounts.models import MasterAccount
        self.master = MasterAccount.objects.select_related("user").get().user  # created by migrate
        self.master.set_password("master-pass-1")
        self.master.save()
        self.admin = make_employee("boss", "Admin")
        self.client = APIClient()

    def login(self, username, password="pass1234"):
        self.client.logout()
        r = self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_master_is_hidden_from_employees_and_admin_cannot_switch_modules(self):
        self.login("boss")
        names = [e["username"] for e in self.client.get("/api/employees/").json()]
        self.assertNotIn(self.master.username, names)
        self.assertEqual(self.client.get("/api/master/modules/").status_code, 403)
        self.assertEqual(self.client.post("/api/master/modules/", {"key": "ink", "enabled": False}, format="json").status_code, 403)
        self.assertEqual(self.client.get("/master/modules/").status_code, 404)

    def test_turned_off_module_is_blocked_for_admin_but_not_master(self):
        self.login(self.master.username, "master-pass-1")
        r = self.client.post("/api/master/modules/", {"key": "ink", "enabled": False}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.client.get("/suppliers/ink/").status_code, 200)
        self.assertEqual(self.client.get("/api/suppliers/ink/").status_code, 200)
        self.login("boss")
        self.assertEqual(self.client.get("/suppliers/ink/").status_code, 403)
        self.assertEqual(self.client.get("/api/suppliers/ink/").status_code, 403)
        self.assertEqual(self.client.get("/suppliers/paper/").status_code, 200)  # other modules untouched
        self.login(self.master.username, "master-pass-1")
        self.client.post("/api/master/modules/", {"key": "ink", "enabled": True}, format="json")
        self.login("boss")
        self.assertEqual(self.client.get("/suppliers/ink/").status_code, 200)


TINY_PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


class CompanyImageAndBackupTests(TestCase):
    def setUp(self):
        from accounts.models import MasterAccount
        self.master = MasterAccount.objects.select_related("user").get().user
        self.admin = make_employee("boss", "Admin")
        self.client = APIClient()
        r = self.client.post("/api/auth/login/", {"username": "boss", "password": "pass1234"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def upload(self, kind, data, name="logo.png"):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return self.client.post(f"/api/company/images/{kind}/", {"file": SimpleUploadedFile(name, data)}, format="multipart")

    def test_logo_upload_is_used_everywhere_and_can_be_reset(self):
        r = self.upload("logo", TINY_PNG)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["has_logo"])
        logo_url = r.json()["logo_url"]
        self.assertTrue(logo_url.startswith("/company/logo/?v="))
        served = self.client.get(logo_url)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertEqual(served.content, TINY_PNG)
        self.assertEqual(self.client.get(r.json()["icon_url"]).content, TINY_PNG)  # logo doubles as the tab icon
        page = self.client.get("/").content.decode()
        self.assertIn(logo_url, page)
        login_page = APIClient().get("/login/").content.decode()
        self.assertIn(logo_url, login_page)
        r = self.client.delete("/api/company/images/logo/")
        self.assertFalse(r.json()["has_logo"])
        self.assertIn("img/logo.png", r.json()["logo_url"])

    def test_built_in_pictures_and_link_preview(self):
        from django.contrib.staticfiles import finders
        for name in ("logo.png", "favicon.png", "apple-touch-icon.png", "og-image.png"):
            self.assertTrue(finders.find(f"img/{name}"), name)
        login_page = APIClient().get("/login/", HTTP_HOST="localhost").content.decode()
        self.assertIn('img/logo.png?v=', login_page)
        self.assertIn('img/apple-touch-icon.png?v=', login_page)
        self.assertIn('property="og:image" content="http://localhost/static/img/og-image.png?v=', login_page)
        # behind Cloudflare the preview address is written with https
        behind = APIClient().get("/login/", HTTP_HOST="localhost", HTTP_X_FORWARDED_PROTO="https").content.decode()
        self.assertIn('content="https://localhost/static/img/og-image.png?v=', behind)
        # with no uploaded logo, /company/logo/ sends the browser to the built-in picture
        r = self.client.get("/company/logo/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("img/logo.png?v=", r["Location"])

    def test_non_pictures_are_refused(self):
        r = self.upload("logo", b"<svg onload=alert(1)></svg>", "x.svg")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.upload("banner", TINY_PNG).status_code, 404)

    def test_backup_leaves_out_master_and_restore_keeps_it(self):
        # the JSON format is what Database Backups falls back to when pg_dump isn't available
        import tempfile
        from pathlib import Path

        from core.api import restore_json
        from core.backups import _json_dump
        with tempfile.TemporaryDirectory() as folder:
            backup = _json_dump(Path(folder) / "b.json").read_text()
        self.assertNotIn(self.master.username, json.loads(backup) and [
            o["fields"].get("username") for o in json.loads(backup) if o["model"] == "auth.user"])
        # a backup whose first login has the master's number must not replace the master
        data = json.loads(backup)
        for o in data:
            if o["model"] == "auth.user" and o["fields"]["username"] == "boss":
                old_pk = o["pk"]
                o["pk"] = self.master.pk
            if o["model"] == "accounts.employee" and o["fields"]["user"] == old_pk:
                o["fields"]["user"] = self.master.pk
        restore_json(json.dumps(data))
        from django.contrib.auth import get_user_model
        master = get_user_model().objects.get(pk=self.master.pk)
        self.assertEqual(master.username, self.master.username)
        self.assertTrue(hasattr(master, "master_account"))
        boss = get_user_model().objects.get(username="boss")
        self.assertNotEqual(boss.pk, self.master.pk)
        self.assertEqual(boss.employee.department, "Admin")
        make_employee("newbie", "DTP")  # numbering still works after a restore


class ProfileTests(TestCase):
    def setUp(self):
        self.emp = make_employee("dina", "DTP")
        make_employee("pran", "Printing")
        self.client = APIClient()
        self.client.post("/api/auth/login/", {"username": "dina", "password": "pass1234"}, format="json")

    def test_view_and_edit_own_profile_but_not_department(self):
        r = self.client.get("/api/profile/")
        self.assertEqual(r.json()["role"], "DTP")
        r = self.client.put("/api/profile/", {"name": "Dina M", "username": "dina", "phone": "999", "email": "d@x.in",
                                              "address": "Aluva", "department": "Admin"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.emp.refresh_from_db()
        self.assertEqual((self.emp.name, self.emp.phone, self.emp.department), ("Dina M", "999", "DTP"))
        r = self.client.put("/api/profile/", {"name": "Dina", "username": "PRAN"}, format="json")
        self.assertEqual(r.status_code, 400)  # someone else's user name

    def test_change_password_needs_the_current_one(self):
        bad = {"current_password": "nope", "new_password": "fresh-pass", "confirm_password": "fresh-pass"}
        self.assertEqual(self.client.post("/api/profile/password/", bad, format="json").status_code, 400)
        good = dict(bad, current_password="pass1234")
        self.assertEqual(self.client.post("/api/profile/password/", good, format="json").status_code, 200)
        self.assertEqual(self.client.get("/api/profile/").status_code, 200)  # still logged in
        self.client.logout()
        r = self.client.post("/api/auth/login/", {"username": "dina", "password": "fresh-pass"}, format="json")
        self.assertEqual(r.status_code, 200)


@override_settings(RENEWAL_SECRET="test-only-renewal-secret-123456")
class SubscriptionTests(TestCase):
    """Expiry date, 15-day cool-off with warnings, then the lock (reports / lists / print stay open)."""

    def setUp(self):
        from accounts.models import MasterAccount
        self.master = MasterAccount.objects.select_related("user").get().user
        self.master.set_password("master-pass-1")
        self.master.save()
        self.admin = make_employee("boss", "Admin")
        self.office = make_employee("fiona", "Front Office")
        self.client = APIClient()

    def login(self, username, password="pass1234"):
        self.client.logout()
        r = self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def expire(self, days_ago):
        from core.models import Subscription
        sub = Subscription.get()
        sub.expires_on = timezone.localdate() - timedelta(days=days_ago)
        sub.save()

    def test_phases_and_cool_off_boundaries(self):
        from datetime import date

        from core.models import Subscription
        from core.subscription import state
        sub = Subscription.get()
        sub.expires_on = date(2026, 12, 31)
        self.assertEqual(state(date(2026, 12, 31), sub)["status"], "active")
        self.assertEqual(state(date(2026, 12, 31), sub)["days_left"], 0)
        first = state(date(2027, 1, 1), sub)
        self.assertEqual((first["status"], first["grace_days_left"], first["lock_display"]), ("grace", 15, "16-01-2027"))
        self.assertEqual(state(date(2027, 1, 15), sub)["grace_days_left"], 1)
        self.assertEqual(state(date(2027, 1, 16), sub)["status"], "locked")
        sub.expires_on = None
        self.assertEqual(state(date(2030, 1, 1), sub)["status"], "none")

    def test_dates_typed_for_codes_are_day_month_year(self):
        from datetime import date

        from core.renewal_codes import clean_install_id, parse_input_date
        self.assertEqual(parse_input_date("09/12/2029"), date(2029, 12, 9))
        self.assertEqual(parse_input_date("9-12-2029"), date(2029, 12, 9))
        self.assertEqual(parse_input_date("2029-12-09"), date(2029, 12, 9))
        self.assertIsNone(parse_input_date("31/02/2029"))
        self.assertIsNone(parse_input_date("12/2029"))
        self.assertEqual(clean_install_id(" k7qma 2xf4r "), "K7QMA-2XF4R")
        self.assertIsNone(clean_install_id("K7QMA"))

    def test_cool_off_warns_but_blocks_nothing(self):
        self.expire(3)
        self.login("fiona")
        r = self.client.get("/orders/new/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "sub-banner grace")
        self.assertEqual(self.client.post("/api/customers/", {"name": "A"}, format="json").status_code, 201)

    def test_locked_system_keeps_reports_lists_and_print(self):
        self.expire(40)
        self.login("fiona")
        for url in ("/orders/new/", "/orders/new/?kind=magazine", "/customers/new/", "/calculator/", "/billing/new/",
                    "/delivery/", "/billing/estimate/", "/suppliers/paper/new/", "/orders/new/?quote=1",
                    "/production/dtp/", "/billing/payments/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 403, url)
            self.assertContains(r, "This screen is locked", status_code=403)
        for url in ("/", "/orders/list/", "/orders/monitor/", "/quotes/", "/customers/", "/billing/invoices/",
                    "/suppliers/paper/", "/reports/", "/about/", "/profile/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertNotEqual(self.client.get("/print/estimate/999/").status_code, 403)  # printing is never locked
        r = self.client.post("/api/customers/", {"name": "A"}, format="json")
        self.assertEqual((r.status_code, r.json()["code"]), (403, "subscription_locked"))
        self.assertEqual(self.client.get("/api/customers/").status_code, 200)
        # the master login is never locked
        self.login(self.master.username, "master-pass-1")
        self.assertEqual(self.client.get("/orders/new/").status_code, 200)
        self.assertEqual(self.client.post("/api/customers/", {"name": "B"}, format="json").status_code, 201)

    def test_renewal_code_made_by_master_and_used_once_by_admin(self):
        from core.models import Subscription, SubscriptionLog, SystemConfig
        self.expire(40)
        my_id = SystemConfig.get().install_id
        self.assertRegex(my_id, r"^[0-9A-Z]{5}-[0-9A-Z]{5}$")
        # only the master login makes codes
        self.login("boss")
        self.assertEqual(self.client.post("/api/subscription/code/", {"install_id": my_id, "expires_on": "09/12/2029"},
                                          format="json").status_code, 403)
        self.login(self.master.username, "master-pass-1")
        r = self.client.post("/api/subscription/code/", {"install_id": my_id.lower(), "expires_on": "09/12/2029"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        code = r.json()["code"]
        self.assertEqual((r.json()["expires_words"], r.json()["this_system"]), ("9 December 2029", True))
        other = self.client.post("/api/subscription/code/", {"install_id": "AAAAA-BBBBB", "expires_on": "09/12/2029"},
                                 format="json").json()["code"]
        # staff can't use codes; the Admin can, once, and only codes made for this system
        self.login("fiona")
        self.assertEqual(self.client.post("/api/subscription/renew/", {"code": code}, format="json").status_code, 403)
        self.login("boss")
        r = self.client.post("/api/subscription/renew/", {"code": other}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("not valid for this system", r.json()["detail"])
        tampered = code[:10] + ("A" if code[10] != "A" else "B") + code[11:]
        self.assertEqual(self.client.post("/api/subscription/renew/", {"code": tampered}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/subscription/renew/", {"code": "hello"}, format="json").status_code, 400)
        r = self.client.post("/api/subscription/renew/", {"code": " " + code.lower().replace("-", " ") + " "}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["renewed"])
        self.assertEqual(str(Subscription.get().expires_on), "2029-12-09")
        log = SubscriptionLog.objects.first()
        self.assertEqual((log.source, log.username), ("code", "boss"))
        self.assertEqual(self.client.get("/orders/new/").status_code, 200)  # unlocked again
        for again in (code, code[:-1] + chr(ord(code[-1]) ^ 1)):  # same code, last letter's spare bits changed
            r = self.client.post("/api/subscription/renew/", {"code": again}, format="json")
            if r.status_code == 400 and "already been used" in r.json()["detail"]:
                continue
            self.assertNotEqual(r.status_code, 200, again)

    def test_codes_need_the_shared_secret(self):
        from django.test import override_settings

        from core.models import SystemConfig
        self.login(self.master.username, "master-pass-1")
        my_id = SystemConfig.get().install_id
        code = self.client.post("/api/subscription/code/", {"install_id": my_id, "expires_on": "09/12/2029"},
                                format="json").json()["code"]
        with override_settings(RENEWAL_SECRET="a-different-secret-on-another-system"):
            r = self.client.post("/api/subscription/renew/", {"code": code}, format="json")
            self.assertEqual(r.status_code, 400)
        with override_settings(RENEWAL_SECRET=""):
            r = self.client.post("/api/subscription/code/", {"install_id": my_id, "expires_on": "09/12/2029"}, format="json")
            self.assertEqual(r.status_code, 400)
            self.assertIn("RENEWAL_SECRET", r.json()["detail"])

    def test_history_is_for_the_master_only(self):
        from core.subscription import set_expiry
        set_expiry(None, "master", username=self.master.username, note="secret note")
        self.login("boss")
        page = self.client.get("/subscription/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'id="history"')
        self.assertEqual(self.client.get("/api/subscription/").json()["history"], [])
        self.login(self.master.username, "master-pass-1")
        self.assertContains(self.client.get("/subscription/"), 'id="history"')
        self.assertTrue(any(h["note"] == "secret note" for h in self.client.get("/api/subscription/").json()["history"]))

    def test_master_can_hide_the_subscription_page(self):
        from core.models import ModuleSetting
        self.expire(40)
        ModuleSetting.objects.create(key="subscription", enabled=False)
        self.login("boss")
        self.assertEqual(self.client.get("/subscription/").status_code, 403)
        self.assertEqual(self.client.get("/api/subscription/").status_code, 403)
        self.assertEqual(self.client.post("/api/subscription/renew/", {"code": "x"}, format="json").status_code, 403)
        page = self.client.get("/")
        self.assertEqual(page.context["subscription"]["can_renew"], False)
        self.assertContains(page, "contact your system provider")
        self.assertNotContains(page, "data-renew>Renew now")
        self.login(self.master.username, "master-pass-1")
        self.assertEqual(self.client.get("/subscription/").status_code, 200)
        self.assertTrue(self.client.get("/").context["subscription"]["can_renew"])

    def test_only_master_sets_the_date_by_hand(self):
        from core.models import Subscription
        self.login("boss")
        self.assertEqual(self.client.put("/api/subscription/date/", {"expires_on": "2030-01-01"}, format="json").status_code, 403)
        self.login(self.master.username, "master-pass-1")
        r = self.client.put("/api/subscription/date/", {"expires_on": "2030-01-01", "note": "paid"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(str(Subscription.get().expires_on), "2030-01-01")
        r = self.client.put("/api/subscription/date/", {"expires_on": None}, format="json")
        self.assertIsNone(Subscription.get().expires_on)
        self.assertEqual(r.json()["state"]["status"], "none")


class BackupAndThemeTests(TestCase):
    def setUp(self):
        import tempfile

        from accounts.models import MasterAccount
        from core.models import SystemConfig
        self.master = MasterAccount.objects.select_related("user").get().user
        self.master.set_password("master-pass-1")
        self.master.save()
        self.admin = make_employee("boss", "Admin")
        self.client = APIClient()
        self.folder = tempfile.mkdtemp(prefix="press_bk_test_")
        config = SystemConfig.get()
        config.backup_dir = self.folder
        config.save()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def login(self, username, password="pass1234"):
        self.client.logout()
        r = self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_backups_and_theme_are_master_only(self):
        self.login("boss")
        for url in ("/api/master/backups/", "/api/master/theme/", "/api/master/backups/download/?file=x"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post("/api/master/backups/restore/", {"file": "x", "confirm": True}, format="json").status_code, 403)
        self.assertEqual(self.client.get("/master/backups/").status_code, 404)
        self.assertEqual(self.client.get("/master/theme/").status_code, 404)

    def test_monthly_and_yearly_backups_are_made_once(self):
        from unittest import mock

        from core import backups
        with mock.patch.object(backups, "find_tools", return_value={"tools": None, "server": 16}):
            self.assertEqual(backups.due_kinds(), ["monthly", "yearly"])
            made = backups.run_due_backups()
            self.assertEqual([m["kind"] for m in made], ["monthly", "yearly"])
            self.assertEqual(backups.due_kinds(), [])
            self.assertEqual(backups.run_due_backups(), [])
        now = timezone.localtime()
        self.assertTrue(made[0]["file"].startswith(f"monthly/press_backup_{now:%Y-%m}."))
        self.assertTrue(made[1]["file"].startswith(f"yearly/press_backup_{now:%Y}."))

    def test_master_lists_downloads_and_cannot_escape_the_folder(self):
        from unittest import mock

        from core import backups
        self.login(self.master.username, "master-pass-1")
        with mock.patch.object(backups, "find_tools", return_value={"tools": None, "server": 16}):
            r = self.client.post("/api/master/backups/")
        self.assertEqual(r.status_code, 200, r.content)
        files = r.json()["files"]
        self.assertEqual(len(files), 1)
        r = self.client.get("/api/master/backups/download/?file=" + files[0]["file"])
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        for bad in ("../../etc/passwd", "manual/../../x.dump", "/etc/passwd", "manual/other.dump"):
            self.assertEqual(self.client.get("/api/master/backups/download/?file=" + bad).status_code, 404, bad)
            r = self.client.post("/api/master/backups/restore/", {"file": bad, "confirm": True}, format="json")
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(self.client.post("/api/master/backups/restore/", {"file": files[0]["file"]}, format="json").status_code, 400)

    def test_master_can_use_own_colours(self):
        self.login("boss")
        self.assertEqual(self.client.post("/api/master/theme/preview/", {"colors": {}}, format="json").status_code, 403)
        self.login(self.master.username, "master-pass-1")
        bad = {"sidebar": "#123456", "primary": "red;} body{display:none", "accent": "#ffffff"}
        r = self.client.post("/api/master/theme/", {"theme": "custom", "colors": bad}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("main colour", r.json()["detail"])
        r = self.client.post("/api/master/theme/preview/", {"colors": {"sidebar": "#FFFFFF", "primary": "ffd54f", "accent": "#00838f"}},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        v = r.json()["vars"]
        self.assertEqual(v["--on-primary"], "#1f2333")   # yellow buttons get dark text
        self.assertNotEqual(v["--side-strong"], "#ffffff")  # white menu gets dark text
        colours = {"sidebar": "#0f2747", "primary": "#1E63C4", "accent": "#d84315"}
        r = self.client.post("/api/master/theme/", {"theme": "custom", "colors": colours}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["custom"]["primary"], "#1e63c4")
        self.login("boss")
        page = self.client.get("/")
        self.assertContains(page, 'data-theme="custom"')
        self.assertContains(page, "--primary: #1e63c4")
        self.client.logout()
        self.assertContains(self.client.get("/login/"), "--primary: #1e63c4")
        # choosing a ready-made theme again keeps the saved colours for later
        self.login(self.master.username, "master-pass-1")
        r = self.client.post("/api/master/theme/", {"theme": "teal"}, format="json")
        self.assertEqual(r.json()["custom"]["sidebar"], "#0f2747")
        self.assertNotContains(self.client.get("/"), 'id="theme-custom"')

    def test_theme_is_used_for_everyone(self):
        self.login(self.master.username, "master-pass-1")
        self.assertEqual(self.client.post("/api/master/theme/", {"theme": "nope"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/master/theme/", {"theme": "teal"}, format="json").status_code, 200)
        self.login("boss")
        self.assertContains(self.client.get("/"), 'data-theme="teal"')
        self.client.logout()
        self.assertContains(self.client.get("/login/"), 'data-theme="teal"')


class GlobalSearchTests(TestCase):
    """Top-bar search: pages and records of every module, only what the login may open."""

    def setUp(self):
        from accounts.models import MasterAccount
        from billing.models import Estimate, EstimateItem, InvoiceItem
        from suppliers.models import InkSupplier, MaterialSupplier, PaperProduct, PaperSellingPrice, PaperSupplier

        self.master = MasterAccount.objects.select_related("user").get().user
        self.master.set_password("master-pass-1")
        self.master.save()
        self.admin = make_employee("boss", "Admin")
        self.office = make_employee("fiona", "Front Office")
        self.dtp = make_employee("dina", "DTP")
        self.client = APIClient()
        self.manu = Customer.objects.create(name="Manu Mohandas", phone="9847000001", address="Kaloor, Kochi",
                                            contact1_name="Leela", contact1_phone="9447001122")
        Customer.objects.create(name="Alfa Traders", phone="9895123456")
        InkSupplier.objects.create(name="Manu Ink System", family="Process", colour="Cyan", phone="0484 220000")
        sup = PaperSupplier.objects.create(name="Paper Manu Sales", place="Aluva", phone="9400011111")
        PaperProduct.objects.create(supplier=sup, family="A4", paper="Manu paper", gsm="70gsm", unit="Ream", cost=250)
        PaperProduct.objects.create(supplier=sup, family="Maplitho", paper="Manu A3", gsm="80gsm", unit="Ream", cost=300)
        MaterialSupplier.objects.create(name="Binders Mart", product_name="Spiral coil", unit="Box", rate=320)
        PaperSellingPrice.objects.create(paper="Manu Art Card", rate=Decimal("4.50"))
        self.order = Order.objects.create(customer=self.manu, customer_name=self.manu.name, customer_phone=self.manu.phone,
                                          job_title="Wedding Cards", copies=500)
        self.quote = Order.objects.create(customer_name="Alfa Traders", job_title="Manu Calendar 2027", is_quote=True)
        bill = Invoice.objects.create(customer_name="Alfa Traders", customer_phone="9895123456", total=Decimal("1180"))
        InvoiceItem.objects.create(invoice=bill, item_name="Manu letter heads", hsn_code="4901",
                                   quantity=1, rate=1000, value=1000, tax_percent=18, tax_amount=180, net_amount=1180)
        self.bill = bill
        est = Estimate.objects.create(party_name="Sunrise School", total=Decimal("500"))
        EstimateItem.objects.create(estimate=est, product_name="Manu notebooks", quantity=10, rate=50, amount=500)
        self.estimate = est

    def login(self, username, password="pass1234"):
        self.client.logout()
        r = self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def search(self, q, **extra):
        r = self.client.get("/api/search/", {"q": q, **extra})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    @staticmethod
    def groups(data):
        return {g["key"]: g for g in data["groups"]}

    def switch(self, key, on):
        self.login(self.master.username, "master-pass-1")
        r = self.client.post("/api/master/modules/", {"key": key, "enabled": on}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_one_word_finds_every_module_with_titles_and_links(self):
        self.login("boss")
        g = self.groups(self.search("manu"))
        self.assertEqual([i["title"] for i in g["customers"]["items"]], ["Manu Mohandas"])
        self.assertEqual(g["customers"]["items"][0]["url"], f"/customers/{self.manu.id}/")
        self.assertEqual([i["title"] for i in g["ink"]["items"]], ["Manu Ink System"])
        self.assertEqual(sorted(i["title"] for i in g["paper"]["items"]), ["A4 Manu paper", "Maplitho Manu A3"])
        self.assertIn("Paper Manu Sales", g["paper"]["items"][0]["sub"])
        self.assertEqual(g["orders"]["items"][0]["url"], f"/orders/{self.order.id}/")  # customer name on the order
        self.assertEqual(g["quotes"]["items"][0]["title"], f"{self.quote.code} Manu Calendar 2027")
        self.assertTrue(self.quote.code.startswith("QT-"))
        bill = g["invoices"]["items"][0]
        self.assertEqual(bill["url"], f"/billing/{self.bill.number}/")
        self.assertEqual(bill["hint"], "Item: Manu letter heads · HSN 4901")  # matched through a bill line
        self.assertEqual(g["estimates"]["items"][0]["url"], f"/billing/estimate/?open={self.estimate.id}")
        self.assertEqual(g["paper_prices"]["items"][0]["title"], "Manu Art Card")
        self.assertNotIn("materials", g)

    def test_pages_by_name_and_extra_words(self):
        self.login("fiona")
        pages = self.groups(self.search("dtp"))["pages"]["items"]
        self.assertEqual(pages[0], {"title": "DTP Section", "sub": "Production", "url": "/production/dtp/"})
        titles = [p["title"] for p in self.groups(self.search("bill"))["pages"]["items"]]
        self.assertIn("New Invoice", titles)
        self.assertNotIn("pages", self.groups(self.search("mary")))  # whole-word starts only ("summary" no)
        self.assertNotIn("Employees", [p["title"] for p in self.groups(self.search("staff")).get("pages", {"items": []})["items"]])

    def test_phone_numbers_contacts_ids_and_several_words(self):
        self.login("fiona")
        g = self.groups(self.search("98470 00001"))
        self.assertEqual(g["customers"]["items"][0]["title"], "Manu Mohandas")
        g = self.groups(self.search("9447001122"))
        self.assertEqual(g["customers"]["items"][0]["hint"], "Contact: Leela · 9447001122")
        g = self.groups(self.search("manu a3"))
        self.assertEqual([i["title"] for i in g["paper"]["items"]], ["Maplitho Manu A3"])
        g = self.groups(self.search(str(self.bill.number)))  # a short number = the record with that number
        self.assertEqual(g["invoices"]["items"][0]["title"], f"{self.bill.code} · Alfa Traders")
        self.assertTrue(self.search("ma")["too_short"])
        self.assertEqual(self.search("ma")["groups"], [])

    def test_limit_and_totals(self):
        self.login("boss")
        g = self.groups(self.search("manu", limit=1))
        self.assertEqual(g["paper"]["total"], 2)
        self.assertEqual(len(g["paper"]["items"]), 1)

    def test_employees_only_for_admin(self):
        self.login("fiona")
        self.assertNotIn("employees", self.groups(self.search("dina")))
        self.login("boss")
        self.assertEqual(self.groups(self.search("dina"))["employees"]["items"][0]["url"], f"/employees/{self.dtp.id}/")

    def test_production_staff_get_their_section_and_job_sheets_only(self):
        self.login("dina")
        g = self.groups(self.search("manu"))
        self.assertEqual(set(g), {"orders"})
        self.assertEqual(g["orders"]["items"][0]["url"], f"/print/work-order/{self.order.id}/")
        self.assertEqual([p["title"] for p in self.groups(self.search("section"))["pages"]["items"]], ["DTP Section"])
        self.assertEqual(self.client.get("/search/?q=manu").status_code, 200)

    def test_turned_off_module_is_left_out_but_master_still_sees_it(self):
        self.switch("ink", False)
        self.assertIn("ink", self.groups(self.search("manu")))  # master
        self.login("fiona")
        self.assertNotIn("ink", self.groups(self.search("manu")))
        pages = self.groups(self.search("ink")).get("pages", {"items": []})["items"]
        self.assertNotIn("Ink Suppliers", [p["title"] for p in pages])

    def test_global_search_module_switch(self):
        self.login("fiona")
        self.assertContains(self.client.get("/"), 'id="gsearch"')
        self.switch("global_search", False)
        page = self.client.get("/").content.decode()  # master: still there, marked off
        self.assertIn('id="gsearch"', page)
        self.assertIn("gsearch is-off", page)
        self.assertEqual(self.client.get("/api/search/", {"q": "manu"}).status_code, 200)
        self.login("fiona")
        self.assertNotContains(self.client.get("/"), 'id="gsearch"')
        self.assertEqual(self.client.get("/api/search/", {"q": "manu"}).status_code, 403)
        self.assertEqual(self.client.get("/search/?q=manu").status_code, 403)
        self.switch("global_search", True)
        self.login("fiona")
        self.assertContains(self.client.get("/"), 'id="gsearch"')

    def test_needs_login(self):
        self.assertIn(self.client.get("/api/search/", {"q": "manu"}).status_code, (401, 403))


class BackupFolderChoiceTests(TestCase):
    """Backups page: the backup folder is chosen from a list; "Back up to this device" gets the new file's name."""

    def setUp(self):
        import tempfile

        from accounts.models import MasterAccount
        from core.models import SystemConfig
        self.master = MasterAccount.objects.select_related("user").get().user
        self.master.set_password("master-pass-1")
        self.master.save()
        self.admin = make_employee("boss", "Admin")
        self.client = APIClient()
        self.folder = tempfile.mkdtemp(prefix="press_bk_choose_")
        for name in ("External", "Office", ".hidden"):
            (__import__("pathlib").Path(self.folder) / name).mkdir()
        config = SystemConfig.get()
        config.backup_dir = self.folder
        config.save()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def login(self, username, password="pass1234"):
        self.client.logout()
        r = self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_master_lists_folders_without_hidden_ones(self):
        from pathlib import Path
        self.login(self.master.username, "master-pass-1")
        r = self.client.get("/api/master/backups/folders/", {"path": self.folder})
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertEqual(data["path"], str(Path(self.folder).resolve()))
        self.assertEqual([f["name"] for f in data["folders"]], ["External", "Office"])
        self.assertTrue(data["writable"])
        self.assertEqual(data["parent"], str(Path(self.folder).resolve().parent))
        self.assertTrue(any(x["name"] == "Home" for x in data["roots"]))
        # a folder that isn't made yet opens its nearest existing parent
        r = self.client.get("/api/master/backups/folders/", {"path": self.folder + "/Office/not-made-yet/deeper"})
        self.assertEqual(r.json()["path"], str((Path(self.folder) / "Office").resolve()))

    def test_only_master_lists_folders(self):
        self.login("boss")
        self.assertEqual(self.client.get("/api/master/backups/folders/").status_code, 403)
        self.client.logout()
        self.assertIn(self.client.get("/api/master/backups/folders/").status_code, (401, 403))

    def test_back_up_now_returns_the_file_to_download(self):
        from unittest import mock

        from core import backups
        self.login(self.master.username, "master-pass-1")
        with mock.patch.object(backups, "find_tools", return_value={"tools": None, "server": 16}):
            r = self.client.post("/api/master/backups/")
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertTrue(data["file"].startswith("manual/press_backup_"))
        self.assertEqual(data["name"], data["file"].split("/")[-1])
        r = self.client.get("/api/master/backups/download/", {"file": data["file"]})
        self.assertEqual(r.status_code, 200)
        self.assertIn(data["name"], r["Content-Disposition"])

    def test_backups_page_has_device_backup_and_folder_choice(self):
        self.login(self.master.username, "master-pass-1")
        page = self.client.get("/master/backups/").content.decode()
        self.assertIn('id="dev-backup"', page)
        self.assertIn('id="browse"', page)


class OrderTrackerTests(TestCase):
    """Order Tracker: every filter, and the dashboard rows that link to it."""

    def setUp(self):
        from billing.models import InvoiceItem
        self.admin = make_employee("boss", "Admin")
        self.dtp = make_employee("dina", "DTP")
        self.client = APIClient()
        r = self.client.post("/api/auth/login/", {"username": "boss", "password": "pass1234"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        today = timezone.localdate()
        self.today = today

        def order(title, days, **extra):
            return Order.objects.create(customer_name=extra.pop("customer_name", "Alfa Traders"), job_title=title,
                                        delivery_date=today + timedelta(days=days) if days is not None else None, **extra)
        self.late = order("Late Flyers", -3, status="processing", dtp_status="finished", printing_status="started")
        self.due_today = order("Today Cards", 0)
        self.due_tomorrow = order("Tomorrow Bills", 1, kind="magazine")
        self.friday = order("Week Calendar", 3)
        self.done = order("Done Posters", -10, status="finished", dtp_status="finished", printing_status="finished",
                          binding_status="finished", delivery_status="finished", payment_status="finished")
        self.part = order("Part Delivered", 5, customer_name="Manu Mohandas", delivery_status="partial")
        Order.objects.create(customer_name="Alfa Traders", job_title="A Quote", is_quote=True, delivery_date=today)
        bill = Invoice.objects.create(customer_name="Alfa Traders", total=Decimal("100"))
        InvoiceItem.objects.create(invoice=bill, order=self.friday, item_name="Week Calendar", quantity=1, rate=100,
                                   value=100, tax_percent=0, tax_amount=0, net_amount=100)

    def ids(self, **params):
        r = self.client.get("/api/orders/tracker/", params)
        self.assertEqual(r.status_code, 200, r.content)
        return [row["id"] for row in r.json()["results"]]

    def test_dashboard_buckets_match_tracker_lists(self):
        dash = self.client.get("/api/dashboard/").json()
        n = dash["notifications"]
        self.assertTrue(dash["tracker"])
        self.assertEqual(len(self.ids(status="active", due="overdue")), n["exceeded"])
        self.assertEqual(self.ids(status="active", due="overdue"), [self.late.id])
        self.assertEqual(self.ids(status="active", due="today"), [self.due_today.id])
        self.assertEqual(self.ids(status="active", due="tomorrow"), [self.due_tomorrow.id])
        day = (self.today + timedelta(days=3)).isoformat()
        self.assertEqual(self.ids(status="active", **{"from": day, "to": day}), [self.friday.id])
        self.assertEqual(len(self.ids(status="active")), n["total"])
        self.assertNotIn(self.done.id, self.ids(status="active"))

    def test_stage_delivery_billing_kind_and_search_filters(self):
        self.assertEqual(self.ids(dtp="finished", status="processing"), [self.late.id])
        self.assertEqual(self.ids(printing="started"), [self.late.id])
        self.assertEqual(self.ids(delivery="partial"), [self.part.id])
        self.assertEqual(self.ids(billing="billed"), [self.friday.id])
        self.assertEqual(self.ids(billing="paid"), [self.done.id])
        self.assertNotIn(self.friday.id, self.ids(billing="unbilled"))
        self.assertEqual(self.ids(kind="magazine"), [self.due_tomorrow.id])
        self.assertEqual(self.ids(q="manu"), [self.part.id])
        self.assertEqual(self.ids(status="finished"), [self.done.id])
        self.assertEqual(len(self.ids()), 6)  # quotes are never listed

    def test_sorting_order_dates_and_bad_values(self):
        self.assertEqual(self.ids(sort="delivery")[:2], [self.done.id, self.late.id])
        self.assertEqual(self.ids(sort="newest")[0], self.part.id)
        self.assertEqual(self.ids(sort="oldest")[0], self.late.id)
        today = self.today.isoformat()
        self.assertEqual(len(self.ids(date="order", **{"from": today, "to": today})), 6)
        self.assertEqual(len(self.ids(status="nonsense", dtp="x", **{"from": "not-a-date"})), 6)
        row = self.client.get("/api/orders/tracker/", {"q": "Week"}).json()["results"][0]
        self.assertTrue(row["invoice"])
        late = self.client.get("/api/orders/tracker/", {"q": "Late"}).json()["results"][0]
        self.assertTrue(late["overdue"])

    def test_page_access_and_module_switch(self):
        from accounts.models import MasterAccount
        self.assertEqual(self.client.get("/orders/tracker/").status_code, 200)
        self.assertContains(self.client.get("/"), 'href="/orders/tracker/"')
        dtp = APIClient()
        dtp.post("/api/auth/login/", {"username": "dina", "password": "pass1234"}, format="json")
        self.assertEqual(dtp.get("/api/orders/tracker/").status_code, 403)
        master = MasterAccount.objects.select_related("user").get().user
        master.set_password("master-pass-1")
        master.save()
        m = APIClient()
        m.post("/api/auth/login/", {"username": master.username, "password": "master-pass-1"}, format="json")
        self.assertEqual(m.post("/api/master/modules/", {"key": "order_tracker", "enabled": False}, format="json").status_code, 200)
        self.assertTrue(m.get("/api/dashboard/").json()["tracker"])  # master still gets the links
        self.assertFalse(self.client.get("/api/dashboard/").json()["tracker"])
        self.assertEqual(self.client.get("/api/orders/tracker/").status_code, 403)
        self.assertEqual(self.client.get("/orders/tracker/").status_code, 403)


class ErrorPagesTests(TestCase):
    """The app's own pages when it can't be reached (service worker) and for errors."""

    def test_service_worker_keeps_the_offline_page_and_logo(self):
        r = self.client.get("/sw.js")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("application/javascript"))
        self.assertEqual(r["Service-Worker-Allowed"], "/")
        body = r.content.decode()
        self.assertIn('const OFFLINE_URL = "/offline/";', body)
        self.assertIn("img/logo.png", body)
        self.assertIn("530", body)  # Cloudflare's "tunnel down" answer gets the app's page

    def test_offline_page_needs_no_login_and_uses_the_theme_colour(self):
        from core.models import SystemConfig
        config = SystemConfig.get()
        config.theme = "blue"
        config.save()
        r = self.client.get("/offline/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "We can't reach the system right now")
        self.assertContains(r, "--e-primary: #1e63c4")
        self.assertNotContains(r, "cloudflare")
        self.assertNotContains(r, "{#")

    def test_healthz(self):
        r = self.client.get("/healthz")
        self.assertEqual((r.status_code, r.content), (200, b"ok"))

    def test_own_404_and_403_pages(self):
        r = self.client.get("/no-such-page/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "Page not found", status_code=404)
        self.assertContains(r, "Go to the dashboard", status_code=404)
        nobody = get_user_model().objects.create_user(username="nobody", password="pass1234")
        self.client.force_login(nobody)  # a login without a department
        r = self.client.get("/customers/")
        self.assertContains(r, "You can't open this page", status_code=403)

    def test_500_page_renders_without_the_database_or_a_request(self):
        from django.template.loader import render_to_string
        html = render_to_string("500.html")
        self.assertIn("Something went wrong", html)
        self.assertIn("Press Management System", html)
        self.assertIn("#8e24aa", html)  # default colours when nothing else is known



class BillPaymentLinesTests(TestCase):
    """Bill Payment: the add-line button sits below the lines, and empty lines are never saved or printed."""

    def setUp(self):
        self.admin = make_employee("boss", "Admin")
        self.client = APIClient()
        r = self.client.post("/api/auth/login/", {"username": "boss", "password": "pass1234"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_add_line_button_is_below_the_lines(self):
        html = self.client.get("/billing/new/").content.decode()
        self.assertIn('id="add-bar"', html)
        self.assertIn("+ Add line", html)
        self.assertNotIn("+ Add Row", html)
        self.assertLess(html.index('<tbody id="rows">'), html.index('id="add-row"'))  # after the table, not in the header
        self.assertIn("Empty lines are never saved or printed", html)

    def test_printout_lists_saved_lines_only(self):
        r = self.client.post("/api/invoices/", {"customer_name": "Walk-in"}, format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        number = r.json()["number"]
        line = {"instant": True, "item_name": "Visiting Cards", "description": "", "hsn_code": "4911",
                "quantity": "100", "rate": "2", "value": "200", "tax_percent": "18"}
        r = self.client.post(f"/api/invoices/{number}/items/", line, format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        r = self.client.post(f"/api/invoices/{number}/save/", format="json")
        self.assertEqual(r.status_code, 200, r.content)
        html = self.client.get(f"/print/invoice/{number}/").content.decode()
        self.assertEqual(html.count("Visiting Cards"), 1)
        self.assertNotIn("Type to add a line", html)

    def test_print_page_has_the_pieces_for_whole_pages(self):
        r = self.client.post("/api/invoices/", {"customer_name": "Walk-in"}, format="json")
        number = r.json()["number"]
        line = {"instant": True, "item_name": "Bill book", "description": "", "hsn_code": "4911",
                "quantity": "2", "rate": "150", "value": "300", "tax_percent": "12"}
        self.client.post(f"/api/invoices/{number}/items/", line, format="json")
        html = self.client.get(f"/print/invoice/{number}/?copy=original").content.decode()
        self.assertIn("<thead><tr><th>Sl No</th>", html)  # headings repeat on every page
        self.assertIn('data-value="300.00" data-tax="36.00" data-net="336.00"', html)  # for carried-forward totals
        for piece in ('id="inv-slim"', 'id="inv-bf"', 'id="inv-cf"', 'id="inv-foot"', 'class="inv-end"'):
            self.assertIn(piece, html)
        self.assertIn('<span data-copy-label>Original for the Recipient</span>', html)  # copy name in the page footer
        self.assertIn("PressPrint.fit", self.client.get(f"/print/invoice/{number}/").content.decode())


class BackupDeleteAndUploadTests(TestCase):
    """Backups: delete a file, and add a file from the user's device (.dump, .sql or .json) to the list."""

    def setUp(self):
        import tempfile

        from accounts.models import MasterAccount
        from core.models import SystemConfig
        self.master = MasterAccount.objects.select_related("user").get().user
        self.master.set_password("master-pass-1")
        self.master.save()
        make_employee("boss", "Admin")
        self.client = APIClient()
        self.folder = tempfile.mkdtemp(prefix="press_bk_up_test_")
        config = SystemConfig.get()
        config.backup_dir = self.folder
        config.save()
        self.client.post("/api/auth/login/", {"username": self.master.username, "password": "master-pass-1"}, format="json")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def upload(self, name, content):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return self.client.post("/api/master/backups/upload/", {"file": SimpleUploadedFile(name, content)}, format="multipart")

    def leftovers(self):
        import os
        folder = os.path.join(self.folder, "uploaded")
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def json_backup(self):
        import os
        from pathlib import Path
        from unittest import mock

        from core import backups
        with mock.patch.object(backups, "find_tools", return_value={"tools": None, "server": 16}):
            made = backups.make_backup("manual")
        return Path(os.path.join(self.folder, made["file"])), made["file"]

    def test_master_only(self):
        self.client.logout()
        self.client.post("/api/auth/login/", {"username": "boss", "password": "pass1234"}, format="json")
        self.assertEqual(self.client.delete("/api/master/backups/", {"file": "manual/x.json"}, format="json").status_code, 403)
        self.assertEqual(self.upload("a.json", b"[]").status_code, 403)

    def test_delete_removes_the_file_and_cannot_escape_the_folder(self):
        path, rel = self.json_backup()
        for bad in ("../../etc/passwd", "manual/../../x.json", "/etc/passwd"):
            self.assertEqual(self.client.delete("/api/master/backups/", {"file": bad}, format="json").status_code, 400, bad)
        r = self.client.delete("/api/master/backups/", {"file": rel}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(path.exists())
        self.assertEqual(r.json()["files"], [])
        self.assertIn("deleted", r.json()["detail"])
        r = self.client.delete("/api/master/backups/", {"file": rel}, format="json")  # already gone
        self.assertEqual(r.status_code, 400)
        self.assertIn("not in the backup folder", r.json()["detail"])

    def test_json_from_a_device_is_listed_not_restored(self):
        from customers.models import Customer
        Customer.objects.create(name="Still Here")
        path, _ = self.json_backup()
        r = self.upload("my backup (old laptop).json", path.read_bytes())
        self.assertEqual(r.status_code, 200, r.content)
        row = next(f for f in r.json()["files"] if f["kind"] == "uploaded")
        self.assertEqual(row["kind_label"], "From a device")
        self.assertTrue(row["file"].startswith("uploaded/press_backup_") and row["file"].endswith("_my-backup-old-laptop.json"), row)
        self.assertEqual(row["format"], "JSON")
        self.assertIn("Press Restore on it", r.json()["detail"])
        self.assertTrue(Customer.objects.filter(name="Still Here").exists())  # nothing restored yet
        self.assertEqual(self.client.get("/api/master/backups/download/?file=" + row["file"]).status_code, 200)

    def test_files_that_cannot_be_used_are_refused_and_not_kept(self):
        import gzip
        header = b"--\n-- PostgreSQL database dump\n--\n\nSET statement_timeout = 0;\n"
        tables = b"CREATE TABLE public.django_migrations (\n    id integer\n);\nCREATE TABLE public.billing_invoice (\n    number integer\n);\n"
        cases = {
            "notes.txt": (b"hello there", "not a backup the app can restore"),
            "empty.dump": (b"", "empty"),
            "x.sql.gz": (gzip.compress(header + tables), "compressed"),
            "shell.sql": (header + b"\\! touch /tmp/press-test-pwned\n" + tables, "psql command"),
            "other.sql": (header + b"CREATE TABLE public.shop (\n    id integer\n);\n", "not a dump of this app"),
            "program.sql": (header + tables + b"COPY public.billing_invoice (number) FROM PROGRAM 'id';\n", "not part of this app"),
            "func.sql": (header + tables + b"CREATE FUNCTION public.f() RETURNS int LANGUAGE sql AS 'select 1';\n", "not part of this app"),
            "bad.json": (b'[{"no": "model"}]', "not a backup made by this app"),
            "nousers.json": (b'[{"model": "core.customer", "pk": 1, "fields": {"name": "A"}}]', "no user accounts"),
        }
        for name, (content, message) in cases.items():
            r = self.upload(name, content)
            self.assertEqual(r.status_code, 400, name)
            self.assertIn(message, r.json()["detail"], name)
        self.assertEqual(self.leftovers(), [])
        r = self.client.post("/api/master/backups/upload/", {}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Choose the backup file", r.json()["detail"])

    def test_plain_sql_rules(self):
        """Owner / grant lines and pg_dump's guard lines are left out; table data is never read as commands."""
        import tempfile
        from pathlib import Path

        from core.backups import _prepare_sql
        sql = ("--\n-- PostgreSQL database dump\n--\n\\restrict abc123\nSET transaction_timeout = 0;\n"
               "CREATE TABLE public.django_migrations (\n    id integer\n);\n"
               "ALTER TABLE public.django_migrations OWNER TO someone_else;\n"
               "CREATE TABLE public.billing_invoice (\n    number integer,\n    note text\n);\n"
               "COPY public.billing_invoice (number, note) FROM stdin;\n1\t\\\\! not a command\n2\t\\N\n\\.\n"
               "GRANT ALL ON SCHEMA public TO PUBLIC;\n\\unrestrict abc123\n")
        src = Path(tempfile.mkdtemp()) / "x.sql"
        src.write_text(sql, encoding="utf-8")
        out = Path(src.parent) / "out.sql"
        with open(out, "w", encoding="utf-8", newline="") as fh:
            _prepare_sql(src, fh)
        text = out.read_text(encoding="utf-8")
        for gone in ("\\restrict", "\\unrestrict", "OWNER TO", "GRANT ", "transaction_timeout"):
            self.assertNotIn(gone, text)
        self.assertIn("1\t\\\\! not a command\n2\t\\N\n\\.\n", text)  # data lines kept exactly
        self.assertIn("CREATE TABLE public.billing_invoice", text)

    def test_real_pg_dump_files_are_accepted(self):
        import os
        import subprocess
        import tempfile

        from core.backups import _pg_env, find_tools, is_postgres
        tools = find_tools(refresh=True)["tools"]
        if not (is_postgres() and tools):
            self.skipTest("pg_dump not available")
        env, name = _pg_env()
        tmp = tempfile.mkdtemp()
        for fmt, ext, label in (("custom", "dump", "PostgreSQL"), ("plain", "sql", "SQL (pg_dump)")):
            target = os.path.join(tmp, f"manual.{ext}")
            subprocess.run([tools["pg_dump"], f"--format={fmt}", f"--file={target}", f"--dbname={name}"], env=env, check=True,
                           capture_output=True)
            with open(target, "rb") as fh:
                r = self.upload(f"manual.{ext}", fh.read())
            self.assertEqual(r.status_code, 200, r.content)
            row = next(f for f in r.json()["files"] if f["kind"] == "uploaded" and f["file"].endswith(f".{ext}"))
            self.assertIn("_manual", row["file"])
            self.assertEqual(row["format"], label)


class NumberingTests(TestCase):
    """Record numbers (INV-0001, WO-0001, QT-0001, CUS-0001 …) and Master → Numbering."""

    def setUp(self):
        from accounts.models import MasterAccount
        self.master = MasterAccount.objects.select_related("user").get().user
        self.master.set_password("master-pass-1")
        self.master.save()
        self.admin = make_employee("boss", "Admin")
        self.client = APIClient()
        self.login("boss")

    def login(self, username, password="pass1234"):
        self.client.logout()
        r = self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def customer(self, name="Alfa Traders"):
        r = self.client.post("/api/customers/", {"name": name}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def order(self, customer, quote=False):
        r = self.client.post("/api/orders/", {"customer": customer["id"], "customer_name": customer["name"],
                                               "job_title": "Calendar", "copies": 10, "rate": "5", "total": "50",
                                               "is_quote": quote}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_every_kind_of_record_gets_its_number(self):
        from billing.models import Estimate
        from suppliers.models import InkSupplier, MaterialSupplier, PaperProduct, PaperSupplier, PrintingProvider
        self.assertRegex(self.admin.code, r"^EMP-\d{4}$")
        c = self.customer()
        self.assertEqual(c["code"], "CUS-0001")
        self.assertEqual(self.client.get("/api/customers/next-id/").json()["next_code"], "CUS-0002")
        nxt = self.client.get("/api/orders/next-id/").json()
        self.assertEqual((nxt["next_code"], nxt["next_quote_code"]), ("WO-0001", "QT-0001"))
        wo1, qt1, wo2, qt2 = self.order(c), self.order(c, True), self.order(c), self.order(c, True)
        # quotes have their own series: no gaps in either
        self.assertEqual([wo1["code"], qt1["code"], wo2["code"], qt2["code"]], ["WO-0001", "QT-0001", "WO-0002", "QT-0002"])
        self.assertEqual(wo1["customer_code"], "CUS-0001")
        self.assertEqual(Estimate.objects.create(party_name="X").code, "EST-0001")
        sup = PaperSupplier.objects.create(name="Paper House")
        self.assertEqual((sup.code, PaperProduct.objects.create(supplier=sup, family="Art", paper="A4").code), ("PAP-0001", "PPR-0001"))
        self.assertEqual(InkSupplier.objects.create(name="Ink Co").code, "INK-0001")
        self.assertEqual(PrintingProvider.objects.create(name="Press One").code, "PRN-0001")
        self.assertEqual(MaterialSupplier.objects.create(name="Glue Co").code, "MAT-0001")
        # a bill: INV number, an order line shows the order's number, an instant line gets CP-0001
        inv = self.client.post("/api/invoices/", {"customer": c["id"], "customer_name": c["name"]}, format="json").json()
        self.assertEqual(inv["code"], "INV-0001")
        line = {"item_name": "Calendar", "hsn_code": "4911", "quantity": "10", "rate": "5", "value": "50", "tax_percent": "12"}
        r = self.client.post(f"/api/invoices/{inv['number']}/items/", dict(line, order=wo1["id"]), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.post(f"/api/invoices/{inv['number']}/items/", dict(line, instant=True), format="json")
        refs = [i["reference"] for i in r.json()["invoice"]["items"]]
        self.assertEqual(refs, ["WO-0001", "CP-0001"])
        page = self.client.get(f"/print/invoice/{inv['number']}/").content.decode()
        self.assertIn("Invoice No: <strong>INV-0001</strong>", page)
        self.assertIn("Order: WO-0001", page)

    def test_a_placed_quote_gets_a_work_order_number(self):
        c = self.customer()
        self.order(c)
        quote = self.order(c, True)
        r = self.client.put(f"/api/orders/{quote['id']}/", {"customer_name": c["name"], "job_title": "Calendar",
                                                            "is_quote": False}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["code"], r.json()["quote_code"]), ("WO-0002", "QT-0001"))
        page = self.client.get(f"/print/work-order/{quote['id']}/").content.decode()
        self.assertIn("Work Order No: WO-0002", page)
        self.assertIn("from quote QT-0001", page)
        self.assertEqual(self.client.get("/api/orders/?search=QT-0001").json()["results"][0]["code"], "WO-0002")

    def test_typed_numbers_find_records(self):
        c = self.customer("Manu Mohandas")
        wo = self.order(c)
        for typed in ("CUS-0001", "cus1", "0001", "1"):
            rows = self.client.get("/api/customers/?search=" + typed).json()
            self.assertEqual([x["code"] for x in rows], ["CUS-0001"], typed)
        for typed in ("WO-0001", "wo1", "1"):
            self.assertEqual(self.client.get("/api/orders/tracker/?q=" + typed).json()["results"][0]["id"], wo["id"], typed)
        g = {x["key"]: x for x in self.client.get("/api/search/?q=wo-0001").json()["groups"]}
        self.assertEqual(g["orders"]["items"][0]["title"], "WO-0001 Calendar")
        self.assertEqual(self.client.get("/api/customers/?search=INV-0001").json(), [])  # another series' prefix

    def test_master_changes_apply_to_new_records_only(self):
        c1 = self.customer()
        self.assertEqual(self.client.get("/api/master/numbering/").status_code, 403)
        self.login(self.master.username, "master-pass-1")
        series = self.client.get("/api/master/numbering/").json()["series"]
        row = next(s for s in series if s["key"] == "customer")
        self.assertEqual((row["prefix"], row["next_code"], row["highest"]), ("CUS", "CUS-0002", 1))
        bad = [
            ({"prefix": "1AB"}, "must start with a letter"),
            ({"prefix": "TOOLONGXX"}, "1 to 8"),
            ({"digits": 9}, "digits must be 3 to 6"),
            ({"next_number": 1}, "more than 1"),
            ({"prefix": "INV"}, "same prefix"),  # the invoices already use INV
            ({"separator": "#"}, "choose -, / or no separator"),
        ]
        for change, message in bad:
            data = dict(row, **change)
            send = [data] + ([next(s for s in series if s["key"] == "invoice")] if change.get("prefix") == "INV" else [])
            r = self.client.put("/api/master/numbering/", {"series": send}, format="json")
            self.assertEqual(r.status_code, 400, change)
            self.assertIn(message, r.json()["detail"], change)
        r = self.client.put("/api/master/numbering/", {"series": [dict(row, prefix="cust", separator="/", digits=5, next_number=100)]},
                            format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("existing numbers stay", r.json()["detail"])
        self.login("boss")
        c2 = self.customer("Beta")
        self.assertEqual(c2["code"], "CUST/00100")
        self.assertEqual(self.client.get(f"/api/customers/{c1['id']}/").json()["code"], "CUS-0001")  # old one unchanged
        self.assertEqual(self.client.get("/api/customers/?search=100").json()[0]["code"], "CUST/00100")

    def test_numbers_for_records_from_an_old_backup(self):
        """Records restored from a backup made before the numbering get numbers; CP12 becomes CP-0012."""
        from billing.models import Invoice, InvoiceItem
        from core import numbering
        from customers.models import Customer
        c = self.customer()
        inv = Invoice.objects.create(customer_name="Old")
        item = InvoiceItem.objects.create(invoice=inv, reference="CP12", item_name="x", quantity=1, rate=1, value=1)
        Customer.objects.filter(pk=c["id"]).update(code=None)
        Invoice.objects.filter(pk=inv.pk).update(code=None)
        numbering.fill_missing()
        self.assertEqual(Customer.objects.get(pk=c["id"]).code, f"CUS-{c['id']:04d}")
        self.assertEqual(Invoice.objects.get(pk=inv.pk).code, f"INV-{inv.pk:04d}")
        item.refresh_from_db()
        self.assertEqual(item.reference, "CP-0012")
        self.assertEqual(numbering.peek("instant"), "CP-0013")  # the series moved past the restored one
