import os
import secrets
import sys

from django.apps import AppConfig
from django.db.models.signals import post_migrate


def ensure_master_login(sender, verbosity=1, using="default", **kwargs):
    """Create the master login after `python manage.py migrate` if there isn't one yet.

    The username and password come from MASTER_USERNAME and MASTER_PASSWORD in the .env
    file (nothing is written in the code). Without MASTER_PASSWORD a strong random password
    is made and printed once. The password is stored encrypted (hashed) like every login.
    """
    from django.contrib.auth import get_user_model

    from django.db import connections

    from .models import MasterAccount

    if MasterAccount._meta.db_table not in connections[using].introspection.table_names():
        return  # going back with `migrate accounts 0001`: the table isn't there
    if MasterAccount.objects.using(using).exists():
        return
    User = get_user_model()
    username = (os.environ.get("MASTER_USERNAME") or "master").strip()
    password = os.environ.get("MASTER_PASSWORD") or ""
    generated = not password
    if generated:
        password = secrets.token_urlsafe(12)
    if User.objects.using(using).filter(username__iexact=username).exists():
        sys.stderr.write(f"\nMaster login NOT created: the username '{username}' is already used by another login.\n"
                         "Set a different MASTER_USERNAME in the .env file and run `python manage.py migrate` again.\n\n")
        return
    user = User(username=username, first_name="Master", is_staff=True, is_superuser=True)
    user.set_password(password)
    user.save(using=using)
    MasterAccount.objects.using(using).create(user=user)
    if verbosity:
        if generated:
            sys.stdout.write(
                "\n================ MASTER LOGIN CREATED ================\n"
                f"  User Name : {username}\n"
                f"  Password  : {password}\n"
                "  Write this password down now - it is shown only once.\n"
                "  (Set MASTER_USERNAME / MASTER_PASSWORD in .env to choose your own,\n"
                "   or change it with: python manage.py master_password)\n"
                "======================================================\n\n")
        else:
            sys.stdout.write(f"\nMaster login '{username}' created from the .env file.\n\n")


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"

    def ready(self):
        post_migrate.connect(ensure_master_login, sender=self, dispatch_uid="press_master_login")
