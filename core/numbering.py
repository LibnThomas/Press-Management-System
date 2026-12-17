"""Record numbers such as INV-0012, WO-0031 or CUS-0005.

Every numbered record has a `code` (its number as people see it): prefix + separator + the running
number with leading zeros. The format of each kind of record is a NumberFormat row that the master
login can change (Master → Numbering).

- The code is written on the record when it is made and never changes afterwards, so a new prefix
  only applies to records made after the change (an issued invoice keeps its number).
- Each kind has its own running number (`next_number`); it only goes up, so a number is never used
  twice in one series. Quotes and work orders have separate series.
- Typed numbers are understood loosely: "INV-0012", "inv12", "0012" and "12" all find INV-0012
  (see number_query).
- The internal record id (in addresses such as /billing/12/) stays as it is.
"""
import re

from django.db import transaction
from django.db.models import Q

# key, label (Master → Numbering), default prefix, model, field holding the number, filter
SERIES = [
    ("invoice", "Invoices", "INV", "billing.Invoice", "code", {}),
    ("order", "Work orders (and magazine orders)", "WO", "orders.Order", "code", {"is_quote": False}),
    ("quote", "Quotes", "QT", "orders.Order", "code", {"is_quote": True}),
    ("estimate", "Estimates", "EST", "billing.Estimate", "code", {}),
    ("instant", "Instant bill items", "CP", "billing.InvoiceItem", "reference", {"order__isnull": True}),
    ("customer", "Customers", "CUS", "customers.Customer", "code", {}),
    ("employee", "Employees", "EMP", "accounts.Employee", "code", {}),
    ("paper_supplier", "Paper suppliers", "PAP", "suppliers.PaperSupplier", "code", {}),
    ("paper_product", "Paper items", "PPR", "suppliers.PaperProduct", "code", {}),
    ("ink_supplier", "Ink suppliers", "INK", "suppliers.InkSupplier", "code", {}),
    ("printing_provider", "Printing providers", "PRN", "suppliers.PrintingProvider", "code", {}),
    ("material_supplier", "Material suppliers", "MAT", "suppliers.MaterialSupplier", "code", {}),
]
KEYS = [s[0] for s in SERIES]
LABELS = {s[0]: s[1] for s in SERIES}
DEFAULT_PREFIX = {s[0]: s[2] for s in SERIES}
_TARGET = {s[0]: s[3:] for s in SERIES}
SEPARATORS = ["-", "/", ""]
MIN_DIGITS, MAX_DIGITS = 3, 6
PREFIX_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,7}$")
TRAILING_RE = re.compile(r"(\d+)\s*$")
TYPED_RE = re.compile(r"^\s*#?\s*([A-Za-z]*)\s*[-/ ]?\s*(\d+)\s*$")


def _apps(apps=None):
    if apps is None:
        from django.apps import apps as global_apps
        return global_apps
    return apps


def target(key, apps=None):
    """(model, field, filter) of a series."""
    label, field, filters = _TARGET[key]
    return _apps(apps).get_model(label), field, filters


def get_format(key, apps=None, lock=False):
    NumberFormat = _apps(apps).get_model("core", "NumberFormat")
    defaults = {"prefix": DEFAULT_PREFIX[key], "separator": "-", "digits": 4, "next_number": 1}
    NumberFormat.objects.get_or_create(key=key, defaults=defaults)
    qs = NumberFormat.objects.select_for_update() if lock else NumberFormat.objects
    return qs.get(key=key)


def render(fmt, number):
    return f"{fmt.prefix}{fmt.separator}{int(number):0{int(fmt.digits)}d}"


def trailing_number(code):
    m = TRAILING_RE.search(str(code or ""))
    return int(m.group(1)) if m else None


def highest(key, apps=None):
    """The highest running number already used in a series (0 if none)."""
    model, field, filters = target(key, apps)
    best = 0
    for code in model._default_manager.filter(**filters).exclude(**{f"{field}__isnull": True}).values_list(field, flat=True):
        n = trailing_number(code)
        if n and n > best:
            best = n
    return best


def _taken(model, field, code):
    return model._default_manager.filter(**{field: code}).exists()


def issue(key, apps=None):
    """Give out the next number of a series (safe when two people save at the same moment)."""
    model, field, _ = target(key, apps)
    with transaction.atomic():
        fmt = get_format(key, apps, lock=True)
        n = max(1, fmt.next_number)
        while _taken(model, field, render(fmt, n)):
            n += 1
        fmt.next_number = n + 1
        fmt.save(update_fields=["next_number", "updated_at"])
        return render(fmt, n)


def peek(key, apps=None):
    """The number the next record of this kind will get (nothing is used up)."""
    model, field, _ = target(key, apps)
    fmt = get_format(key, apps)
    n = max(1, fmt.next_number)
    while _taken(model, field, render(fmt, n)):
        n += 1
    return render(fmt, n)


def sync(apps=None):
    """Move every series past the numbers already in use (after a restore, for example)."""
    for key in KEYS:
        with transaction.atomic():
            fmt = get_format(key, apps, lock=True)
            top = highest(key, apps)
            if fmt.next_number <= top:
                fmt.next_number = top + 1
                fmt.save(update_fields=["next_number", "updated_at"])


def fill_missing(apps=None):
    """Give records without a number one in the current format, keeping their running number (their id).

    Used when the numbering is first installed and after restoring a backup made before it.
    Instant bill items and the order lines of bills get their references in the new form too.
    """
    for key in KEYS:
        if key == "instant":
            continue
        model, field, filters = target(key, apps)
        fmt = get_format(key, apps)
        for obj in model._default_manager.filter(**filters).filter(Q(code__isnull=True) | Q(code="")):
            code = render(fmt, obj.pk)
            obj.code = code if not _taken(model, field, code) else issue(key, apps)
            obj.save(update_fields=["code"])
    _fill_bill_references(apps)
    sync(apps)


def _fill_bill_references(apps=None):
    InvoiceItem = _apps(apps).get_model("billing", "InvoiceItem")
    fmt = get_format("instant", apps)
    old_instant = re.compile(r"^CP(\d+)$")
    for item in InvoiceItem.objects.filter(order__isnull=True):
        m = old_instant.match(item.reference or "")
        if m:
            item.reference = render(fmt, int(m.group(1)))
            item.save(update_fields=["reference"])
    for item in InvoiceItem.objects.filter(order__isnull=False).select_related("order"):
        if item.order.code and item.reference != item.order.code and (item.reference or "").isdigit():
            item.reference = item.order.code
            item.save(update_fields=["reference"])


# ------------------------------------------------------------------ typed numbers
def parse(text):
    """("INV", 12) for "INV-0012", ("", 12) for "12"; None when it isn't a number."""
    m = TYPED_RE.match(str(text or ""))
    return (m.group(1), int(m.group(2))) if m else None


def number_query(text, field="code"):
    """A filter that finds records by a typed number: "INV-0012", "inv12", "0012" or "12"."""
    parsed = parse(text)
    if not parsed:
        return None
    letters, number = parsed
    q = Q(**{f"{field}__iregex": rf"(^|[^0-9])0*{number}$"})
    if letters:
        q &= Q(**{f"{field}__istartswith": letters})
    return q


def find(queryset, text, field="code"):
    """The record with this typed number, or None."""
    text = str(text or "").strip()
    if not text:
        return None
    exact = queryset.filter(**{f"{field}__iexact": text}).first()
    if exact is not None:
        return exact
    q = number_query(text, field)
    return queryset.filter(q).first() if q is not None else None


def stamp(obj, key, save_kwargs):
    """Called from a model's save(): give a new record its number."""
    if obj.code:
        return
    obj.code = issue(key)
    if save_kwargs.get("update_fields") is not None:
        save_kwargs["update_fields"] = list(save_kwargs["update_fields"]) + ["code"]
