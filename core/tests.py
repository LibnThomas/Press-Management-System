"""End-to-end API tests covering the main workflows of the original desktop app."""
import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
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
        nxt = self.client.get("/api/customers/next-id/").json()["next_id"]
        c = self.create_customer()
        self.assertEqual(c["id"], nxt)
        self.assertEqual(self.client.get("/api/customers/next-id/").json()["next_id"], nxt + 1)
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

    def test_backup_and_restore(self):
        self.login("boss")
        Customer.objects.create(name="Backup Me")
        backup = self.client.get("/api/backup/")
        self.assertEqual(backup.status_code, 200)
        Customer.objects.all().delete()
        from django.core.files.uploadedfile import SimpleUploadedFile
        upload = SimpleUploadedFile("b.json", backup.content, content_type="application/json")
        r = self.client.post("/api/restore/", {"file": upload}, format="multipart")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(Customer.objects.filter(name="Backup Me").exists())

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

    def test_non_pictures_are_refused(self):
        r = self.upload("logo", b"<svg onload=alert(1)></svg>", "x.svg")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.upload("banner", TINY_PNG).status_code, 404)

    def test_backup_leaves_out_master_and_restore_keeps_it(self):
        backup = self.client.get("/api/backup/").content.decode()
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
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.client.post("/api/restore/", {"file": SimpleUploadedFile("b.json", json.dumps(data).encode())}, format="multipart")
        self.assertEqual(r.status_code, 200, r.content)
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
