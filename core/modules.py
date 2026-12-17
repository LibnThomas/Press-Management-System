"""Modules the master login can turn on or off.

Each module is one item of the side menu. When a module is off, everybody except the
master login stops seeing it (menu, dashboard and buttons that lead to it) and its pages
and data can't be opened, even by typing the address.

Page rules match the address the browser opens; API rules match the data calls the
module's screens make. A rule is a dict:
    path     address that must match (with "exact": True, the whole path; otherwise the start)
    regex    instead of path, a regular expression for the whole path
    present  query parameters that must be in the address      e.g. ["quote"]
    absent   query parameters that must not be in the address  e.g. ["quote"]
    equals   query parameters with a required value            e.g. {"kind": "magazine"}
    differs  query parameters that must not have this value    e.g. {"kind": "magazine"}
    methods  for API rules: only these request methods (default: all)
"""
import re

WRITE = ["POST", "PUT", "PATCH", "DELETE"]

MODULES = [
    # key, label, menu group, page rules, API rules
    ("global_search", "Global Search", "Dashboard",
     [{"path": "/search/"}], [{"path": "/api/search/"}]),

    ("customers", "Customers", "Customers",
     [{"path": "/customers/"}],
     [{"path": "/api/customers/"}]),

    ("new_order", "New Order", "Work Orders",
     [{"path": "/orders/new/", "exact": True, "absent": ["quote"], "differs": {"kind": "magazine"}}], []),
    ("magazine_order", "Magazine Order", "Work Orders",
     [{"path": "/orders/new/", "exact": True, "absent": ["quote"], "equals": {"kind": "magazine"}}], []),
    ("consult_orders", "Consult Orders", "Work Orders", [{"path": "/orders/list/"}], []),
    ("order_tracker", "Order Tracker", "Work Orders",
     [{"path": "/orders/tracker/"}], [{"path": "/api/orders/tracker/"}]),
    ("quotes", "Quotes", "Work Orders",
     [{"path": "/quotes/"}, {"path": "/orders/new/", "exact": True, "present": ["quote"]}], []),
    ("copy_order", "Copy Order", "Work Orders", [{"path": "/orders/copy/"}], []),
    ("delete_order", "Delete Order", "Work Orders",
     [{"path": "/orders/delete/"}],
     [{"regex": r"^/api/orders/\d+/$", "methods": ["DELETE"]}]),

    ("production_monitor", "Production Monitor", "Production",
     [{"path": "/orders/monitor/"}],
     [{"regex": r"^/api/orders/\d+/admin-finish/$"}]),
    ("dtp_section", "DTP Section", "Production",
     [{"path": "/production/dtp/"}], [{"path": "/api/production/dtp/"}]),
    ("printing_section", "Printing Section", "Production",
     [{"path": "/production/printing/"}], [{"path": "/api/production/printing/"}]),
    ("binding_section", "Binding Section", "Production",
     [{"path": "/production/binding/"}], [{"path": "/api/production/binding/"}]),
    ("delivery", "Delivery", "Production",
     [{"path": "/delivery/"}], [{"path": "/api/deliveries/"}]),

    ("new_invoice", "New Invoice", "Billing",
     [{"path": "/billing/new/"}, {"regex": r"^/billing/\d+/$"}],
     [{"path": "/api/invoices/", "exact": True, "methods": ["POST"]},
      {"path": "/api/invoices/billable-orders/"},
      {"regex": r"^/api/invoices/\d+/(items/.*|save/)$", "methods": WRITE}]),
    ("invoices", "Invoices", "Billing", [{"path": "/billing/invoices/"}], []),
    ("payments", "Payments", "Billing",
     [{"path": "/billing/payments/"}], [{"regex": r"^/api/invoices/\d+/pay/$"}]),
    ("estimate", "Estimate", "Billing",
     [{"path": "/billing/estimate/"}, {"path": "/print/estimate/"}], [{"path": "/api/estimates/"}]),
    ("print_estimate", "Print Estimate", "Billing", [{"path": "/calculator/"}], []),

    ("all_suppliers", "All Suppliers", "Suppliers",
     [{"path": "/suppliers/", "exact": True}], [{"path": "/api/suppliers/summary/"}]),
    ("paper", "Paper", "Suppliers",
     [{"path": "/suppliers/paper/"}], [{"path": "/api/suppliers/paper/", "methods": WRITE}]),
    ("ink", "Ink", "Suppliers",
     [{"path": "/suppliers/ink/"}], [{"path": "/api/suppliers/ink/"}]),
    ("printers", "Printing Providers", "Suppliers",
     [{"path": "/suppliers/printers/"}], [{"path": "/api/suppliers/printers/"}]),
    ("materials", "Materials", "Suppliers",
     [{"path": "/suppliers/materials/"}], [{"path": "/api/suppliers/materials/"}]),
    ("paper_prices", "Paper Selling Price", "Suppliers",
     [{"path": "/suppliers/paper-prices/"}], [{"path": "/api/suppliers/paper-prices/", "methods": WRITE}]),

    ("reports", "Reports", "Reports & Tools",
     [{"path": "/reports/"}], [{"path": "/api/reports/"}]),
    ("employees", "Employees", "Reports & Tools",
     [{"path": "/employees/"}], [{"path": "/api/employees/"}]),
    ("settings", "Settings", "Reports & Tools",
     [{"path": "/settings/"}], [{"path": "/api/company/"}]),
    ("subscription", "Subscription", "Reports & Tools",
     [{"path": "/subscription/"}], [{"path": "/api/subscription/"}]),
    ("about", "About Us", "Reports & Tools", [{"path": "/about/"}], []),
]

KEYS = [m[0] for m in MODULES]
LABELS = {m[0]: m[1] for m in MODULES}


def _matches(rule, path, query, method=None):
    if "methods" in rule and method is not None and method.upper() not in rule["methods"]:
        return False
    if "regex" in rule:
        if not re.match(rule["regex"], path):
            return False
    elif rule.get("exact"):
        if path != rule["path"]:
            return False
    elif not path.startswith(rule["path"]):
        return False
    if any(p not in query for p in rule.get("present", [])):
        return False
    if any(p in query for p in rule.get("absent", [])):
        return False
    if any(query.get(k) != v for k, v in rule.get("equals", {}).items()):
        return False
    if any(query.get(k) == v for k, v in rule.get("differs", {}).items()):
        return False
    return True


def module_for(path, query, method="GET"):
    """The module a request belongs to (None when it belongs to no module)."""
    is_api = path.startswith("/api/")
    for key, _label, _group, pages, apis in MODULES:
        for rule in (apis if is_api else pages):
            if _matches(rule, path, query, method if is_api else None):
                return key
    return None


def disabled_keys(request=None):
    """Keys of the modules that are turned off (read once per request)."""
    if request is not None and hasattr(request, "_press_disabled"):
        return request._press_disabled
    from .models import ModuleSetting
    keys = set(ModuleSetting.objects.filter(enabled=False, key__in=KEYS).values_list("key", flat=True))
    if request is not None:
        request._press_disabled = keys
    return keys


def page_rules(keys):
    """Page rules of the given modules, for the browser to hide links that lead to them."""
    return [{"key": key, "rules": pages} for key, _l, _g, pages, _a in MODULES if key in keys]


def is_master(user):
    """True for the master login (made when the database is migrated)."""
    if not user or not user.is_authenticated:
        return False
    cached = getattr(user, "_press_is_master", None)
    if cached is None:
        from accounts.models import MasterAccount
        cached = MasterAccount.objects.filter(user_id=user.pk).exists()
        user._press_is_master = cached
    return cached
