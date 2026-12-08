import os
import sys

from django.apps import AppConfig
from django.db.models.signals import post_migrate


def ensure_subscription(sender, verbosity=1, using="default", **kwargs):
    """Set the first renewal date after `python manage.py migrate` (only once).

    The date comes from SUBSCRIPTION_EXPIRES=YYYY-MM-DD in the .env file. Left empty, there is
    no expiry until the master login sets a date. Later changes are made in the app
    (renewal API or master login), not in .env.
    """
    from django.db import connections

    from .models import Subscription, SubscriptionLog
    from .subscription import fmt, parse_date

    if Subscription._meta.db_table not in connections[using].introspection.table_names():
        return  # e.g. `migrate core 0003` (going back): the table isn't there
    if Subscription.objects.using(using).exists():
        return
    raw = (os.environ.get("SUBSCRIPTION_EXPIRES") or "").strip()
    expires = parse_date(raw) if raw else None
    if raw and expires is None:
        sys.stderr.write(f"\nSUBSCRIPTION_EXPIRES='{raw}' in .env is not a date (use YYYY-MM-DD). "
                         "No renewal date was set; the master login can set it in the app.\n\n")
    Subscription.objects.using(using).create(pk=1, expires_on=expires)
    SubscriptionLog.objects.using(using).create(
        source="install", new_date=expires,
        note="From SUBSCRIPTION_EXPIRES in .env" if expires else "No SUBSCRIPTION_EXPIRES in .env: no expiry")
    if verbosity and expires:
        sys.stdout.write(f"\nSubscription renewal date set to {fmt(expires)} (from the .env file).\n\n")


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        post_migrate.connect(ensure_subscription, sender=self, dispatch_uid="press_subscription")
