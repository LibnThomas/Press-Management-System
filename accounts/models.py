from django.conf import settings
from django.db import models

from core import numbering
from core.models import Counter


class Employee(models.Model):
    """Staff member (old `user_details` table). Login details live on Django's User."""

    DEPARTMENTS = [
        ("DTP", "DTP"),
        ("Printing", "Printing"),
        ("Binding", "Binding"),
        ("Front Office", "Front Office"),
        ("Admin", "Admin"),
    ]

    id = models.PositiveIntegerField(primary_key=True, editable=False)
    code = models.CharField("Employee no", max_length=24, unique=True, null=True, blank=True, editable=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="employee")
    name = models.CharField(max_length=150)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    department = models.CharField(max_length=20, choices=DEPARTMENTS)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.code or self.id} - {self.name}"

    def save(self, *args, **kwargs):
        if not self.id:
            self.id = Counter.take("employee", Employee)
        numbering.stamp(self, "employee", kwargs)
        super().save(*args, **kwargs)

    @property
    def username(self):
        return self.user.username

    @property
    def home_url(self):
        return {
            "DTP": "/production/dtp/",
            "Printing": "/production/printing/",
            "Binding": "/production/binding/",
        }.get(self.department, "/")


class MasterAccount(models.Model):
    """The master login. It is created when the database is migrated (see accounts/apps.py),
    is not an employee, can't be seen or changed by Admin, and has no restrictions."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="master_account")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Master login: {self.user.username}"
