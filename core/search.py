"""Global Search: one box that finds pages of the system and records in every module.

    GET /api/search/?q=<text>[&limit=6]

Results come in groups (Pages, Customers, Work Orders, Quotes, Invoices, Estimates, Paper, Ink,
Printing Providers, Materials, Paper Selling Price, Employees). Each login only gets the groups
and pages it is allowed to open, and nothing from a module the master login has turned off
(the master still sees those, and the browser marks them "Off").

Matching: every word typed must appear somewhere in the record (any field, any case), so
"manu a4" finds "A4 Manu paper". A phone number typed with spaces or dashes also matches the
number stored without them, and a record number finds that record: "INV-0012", "inv12", "0012" or "12".
The whole feature is the "Global Search" module in Master -> Modules.
"""
import re
from decimal import Decimal
from urllib.parse import parse_qsl, urlsplit

from django.db.models import Case, IntegerField, Q, Value, When
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .api_utils import OFFICE_ROLES, ROLE_ADMIN, user_role
from . import numbering
from .modules import disabled_keys, is_master, module_for

MIN_LENGTH = 3      # letters needed before searching (a number needs only 1: it is looked up as an ID)
DEFAULT_LIMIT = 6   # results per group in the drop-down
MAX_LIMIT = 50      # results per group on the "all results" page
MAX_WORDS = 6

OFFICE, ADMIN, ANYONE, MASTER = "office", "admin", "anyone", "master"

# Pages of the system: title, menu group, address, extra words people may type, who may open it.
# A department name ("DTP") = that department and the office (Admin, Front Office).
PAGES = [
    ("Dashboard", "Home", "/", "home start overview notifications due soon production controller", OFFICE),
    ("Customers", "Customers", "/customers/", "customer list clients parties", OFFICE),
    ("New Customer", "Customers", "/customers/new/", "add customer register client party", OFFICE),
    ("New Order", "Work Orders", "/orders/new/", "work order job add create", OFFICE),
    ("Magazine Order", "Work Orders", "/orders/new/?kind=magazine", "magazine book cover inner pages", OFFICE),
    ("Consult Orders", "Work Orders", "/orders/list/", "work orders list all orders view", OFFICE),
    ("Order Tracker", "Work Orders", "/orders/tracker/",
     "all orders filter status due exceeded overdue today tomorrow dtp printing binding delivered billed paid", OFFICE),
    ("Quotes", "Work Orders", "/quotes/", "quote quotation list", OFFICE),
    ("New Quote", "Work Orders", "/orders/new/?quote=1", "quote quotation add create", OFFICE),
    ("Copy Order", "Work Orders", "/orders/copy/", "repeat duplicate reorder", OFFICE),
    ("Delete Order", "Work Orders", "/orders/delete/", "remove cancel order", OFFICE),
    ("Production Monitor", "Production", "/orders/monitor/", "in production status progress tracking wos", OFFICE),
    ("DTP Section", "Production", "/production/dtp/", "dtp design typesetting prepress", "DTP"),
    ("Printing Section", "Production", "/production/printing/", "printing press machine", "Printing"),
    ("Binding Section", "Production", "/production/binding/", "binding finishing cutting", "Binding"),
    ("Delivery", "Production", "/delivery/", "deliver dispatch copies hand over", OFFICE),
    ("New Invoice", "Billing", "/billing/new/", "bill invoice gst tax billing create", OFFICE),
    ("Invoices", "Billing", "/billing/invoices/", "bills invoice list gst", OFFICE),
    ("Payments", "Billing", "/billing/payments/", "payment received pending collection", OFFICE),
    ("Estimate", "Billing", "/billing/estimate/", "estimation quotation price party", OFFICE),
    ("Print Estimate", "Billing", "/calculator/", "calculator cost costing multipage multi page", OFFICE),
    ("All Suppliers", "Suppliers", "/suppliers/", "suppliers vendors summary", OFFICE),
    ("Paper Suppliers", "Suppliers", "/suppliers/paper/", "paper supplier products gsm reams", OFFICE),
    ("New Paper Supplier", "Suppliers", "/suppliers/paper/new/", "add paper supplier product", OFFICE),
    ("Ink Suppliers", "Suppliers", "/suppliers/ink/", "ink supplier colour color", OFFICE),
    ("New Ink Supplier", "Suppliers", "/suppliers/ink/new/", "add ink supplier", OFFICE),
    ("Printing Providers", "Suppliers", "/suppliers/printers/", "printer outside printing press provider machine rates", OFFICE),
    ("New Printing Provider", "Suppliers", "/suppliers/printers/new/", "add printer printing provider", OFFICE),
    ("Materials Suppliers", "Suppliers", "/suppliers/materials/", "material supplier products", OFFICE),
    ("New Material Supplier", "Suppliers", "/suppliers/materials/new/", "add material supplier", OFFICE),
    ("Paper Selling Price", "Suppliers", "/suppliers/paper-prices/", "paper price rate per sheet cost entry", OFFICE),
    ("Reports", "Reports", "/reports/", "report reports print", OFFICE),
    ("Work Orders Report", "Reports", "/reports/orders/work_orders/", "report orders print", OFFICE),
    ("Pending Works Report", "Reports", "/reports/orders/pending_works/", "report pending in production", OFFICE),
    ("Finished Not Delivered Report", "Reports", "/reports/orders/finished_not_delivered/", "report undelivered", OFFICE),
    ("Delivered Not Billed Report", "Reports", "/reports/orders/delivered_not_billed/", "report unbilled", OFFICE),
    ("Not Attended Report", "Reports", "/reports/orders/not_attended/", "report unattended not started", OFFICE),
    ("Invoice Report", "Reports", "/reports/invoices/", "billing report bills between dates", OFFICE),
    ("Employees", "Staff", "/employees/", "staff users logins departments", ADMIN),
    ("New Employee", "Staff", "/employees/new/", "add staff user login", ADMIN),
    ("Settings", "Settings", "/settings/", "company profile gstin bank logo invoice footer slogan", ADMIN),
    ("Subscription", "Settings", "/subscription/", "renewal expiry", ADMIN),
    ("About Us", "Help", "/about/", "contact mentors", ANYONE),
    ("My Profile", "My account", "/profile/", "account profile", ANYONE),
    ("Edit Profile", "My account", "/profile/?edit=1", "account profile change name phone email", ANYONE),
    ("Change Password", "My account", "/profile/password/", "password", ANYONE),
    ("Modules", "Master", "/master/modules/", "turn on off modules", MASTER),
    ("Database Backups", "Master", "/master/backups/", "backup restore", MASTER),
    ("Theme", "Master", "/master/theme/", "colours colors theme", MASTER),
    ("Numbering", "Master", "/master/numbering/", "record numbers prefix invoice number format", MASTER),
]


# ---------------------------------------------------------------- small helpers
def inr(value):
    """1234567.5 -> '₹12,34,567.50' (Indian grouping, like the rest of the app)."""
    value = Decimal(value or 0).quantize(Decimal("0.01"))
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ",".join(re.findall(r"\d{1,2}", head[::-1]))[::-1]
        whole = head + "," + tail
    return f"{sign}₹{whole}.{frac}"


def ddmmyyyy(value):
    return value.strftime("%d-%m-%Y") if value else ""


def join(*parts):
    return " · ".join(str(p).strip() for p in parts if p not in (None, "") and str(p).strip())


def first_line(text):
    return (text or "").strip().splitlines()[0] if (text or "").strip() else ""


class Terms:
    """What was typed, split into the forms the queries need."""

    def __init__(self, text):
        text = re.sub(r"\s+", " ", (text or "").strip())[:120]
        self.text = text
        self.words = [w for w in text.split(" ") if w][:MAX_WORDS]
        parsed = numbering.parse(text) if len(text) <= 24 else None
        self.number = parsed[1] if parsed and parsed[1] < 10 ** 9 else None  # a record number was typed
        digits = re.sub(r"\D", "", text)
        # "98470 12345" or "+91-98470-12345" also matches "9847012345"
        self.digits = digits if len(digits) >= 5 and re.fullmatch(r"[\d\s+\-().]+", text) else ""
        self.short = len(text) < MIN_LENGTH

    def matches(self, *values):
        """True when every word is somewhere in these values (used to explain why a record matched)."""
        blob = " ".join(str(v) for v in values if v).lower()
        return bool(self.words) and all(w.lower() in blob for w in self.words)


def where(terms, fields, phone_fields=(), id_field=None):
    """Every word in at least one field; or the phone digits; or the record's number."""
    cond = None
    if not terms.short:
        cond = Q()
        for word in terms.words:
            part = Q()
            for field in fields:
                part |= Q(**{f"{field}__icontains": word})
            cond &= part
        if terms.digits:
            for field in phone_fields:
                cond |= Q(**{f"{field}__icontains": terms.digits})
    if id_field and terms.number is not None:
        by_number = numbering.number_query(terms.text, id_field)
        cond = by_number if cond is None else cond | by_number
    return cond


def ranked(qs, terms, title_field, id_field=None):
    """Best matches first: the number itself, then titles that start with the text, then the rest."""
    whens = []
    if id_field and terms.number is not None:
        whens.append(When(numbering.number_query(terms.text, id_field), then=Value(0)))
    if terms.text:
        whens.append(When(**{f"{title_field}__iexact": terms.text, "then": Value(1)}))
        whens.append(When(**{f"{title_field}__istartswith": terms.words[0], "then": Value(2)}))
        whens.append(When(**{f"{title_field}__icontains": terms.words[0], "then": Value(3)}))
    return qs.annotate(_rank=Case(*whens, default=Value(4), output_field=IntegerField()))


def search_model(model, terms, fields, title_field, limit, order=(), phone_fields=(), id_field=None,
                 base=None, related=()):
    """(total, first `limit` records) for one table. Matches through related rows (bill lines,
    print sections) are found with a sub-query, so a record is listed once."""
    cond = where(terms, fields, phone_fields, id_field)
    if cond is None:
        return 0, []
    qs = base if base is not None else model.objects.all()
    if any("__" in f for f in fields):
        qs = qs.filter(pk__in=model.objects.filter(cond).values("pk"))
    else:
        qs = qs.filter(cond)
    total = qs.count()
    if not total:
        return 0, []
    qs = ranked(qs, terms, title_field, id_field).order_by("_rank", *order)
    if related:
        qs = qs.prefetch_related(*related)
    return total, list(qs[:limit])


def contact_hint(terms, obj, count):
    """'Contact: Manu · 98470 00001' when the match was one of the contact persons."""
    for n in range(1, count + 1):
        name, phone = getattr(obj, f"contact{n}_name", ""), getattr(obj, f"contact{n}_phone", "")
        if (name or phone) and (terms.matches(name, phone) or (terms.digits and terms.digits in (phone or ""))):
            return "Contact: " + join(name, phone)
    return ""


# ---------------------------------------------------------------- who may see what
class Access:
    def __init__(self, request):
        self.user = request.user
        self.role = user_role(request.user)
        self.master = is_master(request.user)
        self.off = set() if self.master else disabled_keys(request)
        self.office = self.role in OFFICE_ROLES
        self.admin = self.role == ROLE_ADMIN

    def module_on(self, *keys):
        """True when at least one of these modules is on (the master sees everything)."""
        return self.master or any(k not in self.off for k in keys)

    def page_allowed(self, url, who):
        if who == MASTER:
            if not self.master:
                return False
        elif who == ADMIN:
            if not self.admin:
                return False
        elif who == OFFICE:
            if not self.office:
                return False
        elif who != ANYONE and not (self.office or self.role == who):
            return False
        parts = urlsplit(url)
        key = module_for(parts.path, dict(parse_qsl(parts.query)), "GET")
        return key is None or self.master or key not in self.off


# ---------------------------------------------------------------- the groups
def group(key, title, icon, total, items, list_url=""):
    return {"key": key, "title": title, "icon": icon, "total": total, "items": items, "list_url": list_url}


def search_pages(terms, access, limit):
    if terms.short:
        return None
    found = []
    typed = [w.lower() for w in terms.words]
    for title, menu, url, words, who in PAGES:
        # each typed word must start a word of the page's name, menu group or extra words
        # ("dtp" finds DTP Section, "mary" does not find "summary")
        tokens = re.findall(r"[a-z0-9]+", f"{title} {menu} {words}".lower())
        if not all(any(t.startswith(w) for t in tokens) for w in typed) or not access.page_allowed(url, who):
            continue
        low, first = title.lower(), terms.words[0].lower()
        rank = 0 if low == terms.text.lower() else 1 if low.startswith(first) else 2 if first in low else 3
        found.append((rank, title, menu, url))
    found.sort(key=lambda r: r[0])
    items = [{"title": t, "sub": m, "url": u} for _r, t, m, u in found[:limit]]
    return group("pages", "Pages", "i-layers", len(found), items) if found else None


def search_customers(terms, access, limit):
    from customers.models import Customer

    if not (access.office and access.module_on("customers")):
        return None
    contacts = [f"contact{n}_{k}" for n in range(1, 5) for k in ("name", "phone")]
    total, rows = search_model(
        Customer, terms, ["name", "phone", "address", "email", "gstin", *contacts], "name", limit,
        order=("name",), phone_fields=["phone", *[c for c in contacts if c.endswith("phone")]], id_field="code")
    items = []
    for c in rows:
        hint = "" if terms.matches(c.name) else contact_hint(terms, c, 4)
        if not hint and terms.matches(c.gstin):
            hint = "GSTIN: " + c.gstin
        items.append({"title": c.name, "sub": join(c.code, c.phone, first_line(c.address), c.email),
                      "hint": hint, "url": f"/customers/{c.id}/"})
    return group("customers", "Customers", "i-users", total, items, "/customers/") if total else None


ORDER_FIELDS = ["job_title", "quote_code", "customer_name", "customer_phone", "customer_email", "description",
                "finish_format", "inks", "sections__paper", "sections__paper_family", "sections__supplier",
                "sections__printing_press"]


def order_items(terms, rows, url_for):
    items = []
    for o in rows:
        hint = ""
        if not terms.matches(o.job_title, o.customer_name, o.customer_phone):
            for s in o.sections.all():
                if terms.matches(s.paper, s.paper_family, s.supplier, s.printing_press):
                    hint = "Paper: " + join(s.paper_family, s.paper, s.supplier)
                    break
            if not hint and terms.matches(o.description):
                hint = "Note: " + first_line(o.description)[:90]
        status = "Quote" if o.is_quote else o.get_status_display()
        if o.kind == "magazine":
            status = ("Magazine quote" if o.is_quote else "Magazine · " + status)
        tone = "" if o.is_quote else ("good" if o.status in ("finished", "admin") else "warn")
        items.append({
            "title": f"{o.code} {o.job_title}",
            "sub": join(o.customer_name, o.customer_phone,
                        f"Delivery {ddmmyyyy(o.delivery_date)}" if o.delivery_date else "",
                        f"{o.copies} copies" if o.copies else ""),
            "hint": hint, "badge": status, "tone": tone, "url": url_for(o)})
    return items


def search_orders(terms, access, limit, quotes=False):
    from orders.models import Order

    if quotes:
        if not (access.office and access.module_on("quotes")):
            return None
    elif access.office:
        if not access.module_on("consult_orders", "order_tracker", "new_order", "production_monitor"):
            return None
    elif access.role in ("DTP", "Printing", "Binding"):
        # production staff open the A4 job sheet of a work order
        if not access.module_on({"DTP": "dtp_section", "Printing": "printing_section",
                                 "Binding": "binding_section"}[access.role]):
            return None
    else:
        return None
    base = Order.objects.filter(is_quote=quotes)
    total, rows = search_model(Order, terms, ORDER_FIELDS, "job_title", limit, order=("-id",),
                               phone_fields=["customer_phone"], id_field="code", base=base, related=("sections",))
    if not total:
        return None
    url_for = (lambda o: f"/orders/{o.id}/") if access.office else (lambda o: f"/print/work-order/{o.id}/")
    if quotes:
        return group("quotes", "Quotes", "i-quote", total, order_items(terms, rows, url_for), "/quotes/")
    return group("orders", "Work Orders", "i-file", total, order_items(terms, rows, url_for),
                 "/orders/list/" if access.office else "")


def search_invoices(terms, access, limit):
    from billing.models import Invoice

    if not (access.office and access.module_on("invoices", "new_invoice")):
        return None
    total, rows = search_model(
        Invoice, terms, ["customer_name", "customer_phone", "customer_email", "customer_gstin", "customer_address",
                         "items__item_name", "items__description", "items__hsn_code", "items__reference"],
        "customer_name", limit, order=("-number",), phone_fields=["customer_phone"], id_field="code",
        related=("items",))
    editable = access.module_on("new_invoice")
    items = []
    for b in rows:
        hint = ""
        if not terms.matches(b.customer_name, b.customer_phone):
            for line in b.items.all():
                if terms.matches(line.item_name, line.description, line.hsn_code, line.reference):
                    hint = "Item: " + join(line.item_name, f"HSN {line.hsn_code}" if line.hsn_code else "")
                    break
        tone = {"paid": "good", "pending": "warn"}.get(b.status, "")
        items.append({"title": f"{b.code} · {b.customer_name}",
                      "sub": join(ddmmyyyy(b.date), inr(b.total), b.customer_phone),
                      "hint": hint, "badge": b.get_status_display(), "tone": tone,
                      "url": f"/billing/{b.number}/" if editable else f"/print/invoice/{b.number}/"})
    return group("invoices", "Invoices", "i-receipt", total, items, "/billing/invoices/") if total else None


def search_estimates(terms, access, limit):
    from billing.models import Estimate

    if not (access.office and access.module_on("estimate")):
        return None
    total, rows = search_model(Estimate, terms, ["party_name", "items__product_name"], "party_name", limit,
                               order=("-id",), id_field="code", related=("items",))
    items = []
    for e in rows:
        hint = ""
        if not terms.matches(e.party_name):
            line = next((i for i in e.items.all() if terms.matches(i.product_name)), None)
            hint = "Item: " + line.product_name if line else ""
        items.append({"title": f"{e.code} · {e.party_name}", "sub": join(ddmmyyyy(e.date), inr(e.total)),
                      "hint": hint, "url": f"/billing/estimate/?open={e.id}"})
    return group("estimates", "Estimates", "i-quote", total, items, "/billing/estimate/") if total else None


def search_paper(terms, access, limit):
    from suppliers.models import PaperProduct

    if not (access.office and access.module_on("paper")):
        return None
    contacts = [f"supplier__contact{n}_{k}" for n in range(1, 5) for k in ("name", "phone")]
    total, rows = search_model(
        PaperProduct, terms, ["family", "paper", "gsm", "unit", "note", "supplier__name", "supplier__place",
                              "supplier__phone", "supplier__address", *contacts],
        "paper", limit, order=("supplier__name", "family", "paper"),
        phone_fields=["supplier__phone", *[c for c in contacts if c.endswith("phone")]], id_field="code",
        base=PaperProduct.objects.select_related("supplier"))
    items = []
    for p in rows:
        s = p.supplier
        title = " ".join(x.strip() for x in (p.family, p.paper) if x and x.strip()) or s.name
        items.append({"title": title, "sub": join(p.code, s.name, s.place, p.gsm, p.unit, inr(p.cost) if p.cost else ""),
                      "hint": contact_hint(terms, s, 4) if not terms.matches(title, s.name) else "",
                      "url": f"/suppliers/paper/{p.id}/"})
    return group("paper", "Paper", "i-file", total, items, "/suppliers/paper/") if total else None


def search_suppliers(terms, access, limit, key):
    from suppliers.models import InkSupplier, MaterialSupplier, PrintingProvider

    if not (access.office and access.module_on(key)):
        return None
    common = ["name", "place", "phone", "address"]
    if key == "ink":
        contacts = [f"contact{n}_{k}" for n in (1, 2) for k in ("name", "phone")]
        total, rows = search_model(InkSupplier, terms, [*common, "family", "colour", "unit", "note", *contacts],
                                   "name", limit, order=("name",),
                                   phone_fields=["phone", "contact1_phone", "contact2_phone"], id_field="code")
        items = [{"title": r.name, "sub": join(r.code, r.family, r.colour, r.unit, inr(r.avg_cost) if r.avg_cost else "",
                                               r.phone, r.place),
                  "hint": contact_hint(terms, r, 2) if not terms.matches(r.name) else "",
                  "url": f"/suppliers/ink/{r.id}/"} for r in rows]
        return group("ink", "Ink", "i-activity", total, items, "/suppliers/ink/") if total else None
    if key == "printers":
        contacts = [f"contact{n}_{k}" for n in (1, 2) for k in ("name", "phone")]
        total, rows = search_model(PrintingProvider, terms,
                                   [*common, "firm", "machine", "max_size", "min_size", "note", *contacts],
                                   "name", limit, order=("name",),
                                   phone_fields=["phone", "contact1_phone", "contact2_phone"], id_field="code")
        items = [{"title": r.name, "sub": join(r.code, r.firm, r.machine, r.phone, r.place),
                  "hint": contact_hint(terms, r, 2) if not terms.matches(r.name) else "",
                  "url": f"/suppliers/printers/{r.id}/"} for r in rows]
        return (group("printers", "Printing Providers", "i-printer", total, items, "/suppliers/printers/")
                if total else None)
    total, rows = search_model(MaterialSupplier, terms, [*common, "product_name", "unit"], "name", limit,
                               order=("name",), phone_fields=["phone"], id_field="code")
    items = [{"title": r.name, "sub": join(r.code, r.product_name, r.unit, inr(r.rate) if r.rate else "", r.phone, r.place),
              "url": f"/suppliers/materials/{r.id}/"} for r in rows]
    return group("materials", "Materials", "i-box", total, items, "/suppliers/materials/") if total else None


def search_paper_prices(terms, access, limit):
    from suppliers.models import PaperSellingPrice

    if not (access.office and access.module_on("paper_prices")):
        return None
    total, rows = search_model(PaperSellingPrice, terms, ["paper"], "paper", limit, order=("paper",))
    items = [{"title": r.paper, "sub": f"Selling price {inr(r.rate)} per sheet",
              "url": f"/suppliers/paper-prices/?open={r.id}"} for r in rows]
    return (group("paper_prices", "Paper Selling Price", "i-wallet", total, items, "/suppliers/paper-prices/")
            if total else None)


def search_employees(terms, access, limit):
    from accounts.models import Employee

    if not (access.admin and access.module_on("employees")):
        return None
    total, rows = search_model(Employee, terms, ["name", "phone", "email", "department", "address", "user__username"],
                               "name", limit, order=("name",), phone_fields=["phone"], id_field="code",
                               base=Employee.objects.select_related("user"))
    items = [{"title": e.name, "sub": join(e.code, e.department, e.user.username if e.user_id else "", e.phone, e.email),
              "url": f"/employees/{e.id}/"} for e in rows]
    return group("employees", "Employees", "i-users", total, items, "/employees/") if total else None


def run_search(request, text, limit=DEFAULT_LIMIT):
    terms = Terms(text)
    if not terms.text or (terms.short and terms.number is None):
        return {"query": terms.text, "too_short": True, "min_length": MIN_LENGTH, "groups": []}
    access = Access(request)
    finders = [
        lambda: search_pages(terms, access, limit),
        lambda: search_customers(terms, access, limit),
        lambda: search_orders(terms, access, limit),
        lambda: search_orders(terms, access, limit, quotes=True),
        lambda: search_invoices(terms, access, limit),
        lambda: search_estimates(terms, access, limit),
        lambda: search_paper(terms, access, limit),
        lambda: search_suppliers(terms, access, limit, "ink"),
        lambda: search_suppliers(terms, access, limit, "printers"),
        lambda: search_suppliers(terms, access, limit, "materials"),
        lambda: search_paper_prices(terms, access, limit),
        lambda: search_employees(terms, access, limit),
    ]
    groups = [g for g in (find() for find in finders) if g]
    return {"query": terms.text, "too_short": False, "min_length": MIN_LENGTH, "groups": groups,
            "total": sum(g["total"] for g in groups)}


class SearchAPI(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        try:
            limit = max(1, min(MAX_LIMIT, int(request.query_params.get("limit", DEFAULT_LIMIT))))
        except (TypeError, ValueError):
            limit = DEFAULT_LIMIT
        return Response(run_search(request, request.query_params.get("q", ""), limit))
