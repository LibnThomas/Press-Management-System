"""Create (or reset) an Admin employee login.

    python manage.py create_admin --username admin --password secret --name "Administrator"

Without --password you are prompted for it.
"""
import getpass

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Employee


class Command(BaseCommand):
    help = "Create an Admin employee who can log in to the Press Management web app."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="admin")
        parser.add_argument("--password")
        parser.add_argument("--name", default="Administrator")
        parser.add_argument("--email", default="")

    @transaction.atomic
    def handle(self, *args, **opts):
        password = opts["password"]
        if not password:
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Password (again): "):
                raise CommandError("Passwords do not match.")
        if not password:
            raise CommandError("A password is required.")
        User = get_user_model()
        user, created = User.objects.get_or_create(username=opts["username"])
        user.set_password(password)
        user.is_staff = True
        user.is_superuser = True
        user.email = opts["email"]
        user.first_name = opts["name"][:150]
        user.save()
        employee = getattr(user, "employee", None)
        if employee is None:
            Employee.objects.create(user=user, name=opts["name"], email=opts["email"], department="Admin")
        else:
            employee.department = "Admin"
            employee.save()
        verb = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{verb} admin login '{user.username}'."))
