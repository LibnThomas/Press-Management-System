"""Subscription (renewal date), cool-off period and the lock that follows it.

    active   today is on or before the renewal date (or no date is set)
    grace    the date has passed: SUBSCRIPTION_GRACE_DAYS days (15) of daily warnings, nothing is blocked
    locked   the cool-off is over: only reports, printing, read-only lists, the dashboard and the
             renewal page work; adding, changing, billing and Print Estimate are blocked until the
             Admin renews (or the master login sets a new date). The master login is never locked.

Renewal: the master login makes a renewal code from the new date and the client's Installation ID;
the client's Admin pastes the code and the date is updated (see core/renewal_codes.py).
"""
import re
from datetime import date, datetime, timedelta

from django.conf import settings
from django.utils import timezone

from .modules import _matches

WRITE = {"POST", "PUT", "PATCH", "DELETE"}

# screens that add, change or calculate - blocked when the system is locked
# (lists such as Consult Orders, Quotes, Production Monitor, Invoices, Customers and Suppliers stay open read-only)
LOCKED_PAGES = [
    {"path": "/orders/new/"},            # new order, magazine order, new quote
    {"path": "/orders/copy/"},
    {"path": "/orders/delete/"},
    {"path": "/production/"},            # DTP / Printing / Binding work queues
    {"path": "/delivery/"},
    {"path": "/billing/new/"},
    {"regex": r"^/billing/\d+/$"},      # bill editor
    {"path": "/billing/payments/"},
    {"path": "/billing/estimate/"},
    {"path": "/calculator/"},            # Print Estimate
    {"path": "/employees/"},
    {"path": "/settings/"},
    {"regex": r"^.*/new/$"},             # any other "add new" screen (customer, supplier, ...)
]
# pages that always open (checked first, so e.g. printing an estimate still works)
ALLOWED_PAGES = ["/print/", "/reports/", "/subscription/", "/profile/", "/about/", "/login/",
                 "/company/", "/static/", "/master/", "/django-admin/", "/healthz"]
# changes that are still allowed: logging in and out, own profile / password, renewing
ALLOWED_WRITES = ["/api/auth/", "/api/profile/", "/api/subscription/"]

LOCK_MESSAGE = ("The subscription has expired and the system is locked. You can still view reports, "
                "lists and print, but nothing can be added or changed until the subscription is renewed.")


def grace_days():
    return int(getattr(settings, "SUBSCRIPTION_GRACE_DAYS", 15))


def fmt(d):
    return d.strftime("%d-%m-%Y") if d else ""


def state(today=None, sub=None):
    """Where the subscription stands today (a plain dict, also sent to the browser)."""
    from .models import Subscription

    sub = sub or Subscription.get()
    today = today or timezone.localdate()
    exp = sub.expires_on
    info = {
        "status": "active", "expires_on": exp.isoformat() if exp else None, "expires_display": fmt(exp),
        "days_left": None, "grace_days": grace_days(), "grace_days_left": None,
        "lock_on": None, "lock_display": "",
    }
    if exp is None:
        info["status"] = "none"
        return info
    lock_on = exp + timedelta(days=grace_days() + 1)  # first locked day
    info["lock_on"], info["lock_display"] = lock_on.isoformat(), fmt(lock_on)
    if today <= exp:
        info["days_left"] = (exp - today).days
    elif today < lock_on:
        info["status"] = "grace"
        info["grace_days_left"] = (lock_on - today).days
    else:
        info["status"] = "locked"
    return info


def request_state(request):
    """state() worked out once per request."""
    if not hasattr(request, "_press_sub"):
        request._press_sub = state()
    return request._press_sub


def blocked(path, query, method):
    """True when this request isn't allowed while the system is locked."""
    if path.startswith("/api/"):
        return method.upper() in WRITE and not any(path.startswith(p) for p in ALLOWED_WRITES)
    if path == "/" or any(path.startswith(p) for p in ALLOWED_PAGES):
        return False
    return any(_matches(rule, path, query) for rule in LOCKED_PAGES)


def browser_rules():
    """Same rules for the browser, so links to blocked screens open the renewal pop-up instead."""
    return {"allow": ["/"] + ALLOWED_PAGES, "rules": LOCKED_PAGES}


# ------------------------------------------------------------------ dates in .env
FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d.%m.%Y", "%d %b %Y", "%d %B %Y",
           "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y", "%Y%m%d"]


def parse_date(value):
    """A date such as 2027-12-31, 31-12-2027 or 31/12/2027 (SUBSCRIPTION_EXPIRES in .env)."""
    result = None
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r"\d{9,13}", value.strip())):
        stamp = float(value)
        if stamp > 1e11:  # milliseconds
            stamp /= 1000
        try:
            result = timezone.localtime(datetime.fromtimestamp(stamp, tz=timezone.get_current_timezone())).date()
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, str):
        text = value.strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}", text):
            try:
                if len(text) == 10:
                    result = date.fromisoformat(text)
                else:
                    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
                    result = timezone.localtime(moment).date() if timezone.is_aware(moment) else moment.date()
            except ValueError:
                try:
                    result = date.fromisoformat(text[:10])
                except ValueError:
                    result = None
        else:
            for f in FORMATS:
                try:
                    result = datetime.strptime(text, f).date()
                    break
                except ValueError:
                    continue
    if result is None or not (2000 <= result.year <= 2200):
        return None
    return result


# ------------------------------------------------------------------ changing the date
def set_expiry(new_date, source, username="", code="", note=""):
    """Save a new renewal date and log the change. Returns the new state."""
    from .models import Subscription, SubscriptionLog

    sub = Subscription.get()
    old = sub.expires_on
    sub.expires_on = new_date
    sub.save()
    SubscriptionLog.objects.create(source=source, username=username or "", old_date=old, new_date=new_date,
                                   code=code, note=(note or "")[:255])
    return state(sub=sub)
