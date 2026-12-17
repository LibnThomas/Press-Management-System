from django.db import models

from core import numbering
from core.models import Counter


class Customer(models.Model):
    """Customer master (old `customer` table) with up to four contact persons."""

    id = models.PositiveIntegerField(primary_key=True, editable=False)
    code = models.CharField("Customer no", max_length=24, unique=True, null=True, blank=True, editable=False)
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.CharField(max_length=150, blank=True)
    gstin = models.CharField("GSTIN", max_length=30, blank=True)
    contact1_name = models.CharField(max_length=120, blank=True)
    contact1_phone = models.CharField(max_length=40, blank=True)
    contact2_name = models.CharField(max_length=120, blank=True)
    contact2_phone = models.CharField(max_length=40, blank=True)
    contact3_name = models.CharField(max_length=120, blank=True)
    contact3_phone = models.CharField(max_length=40, blank=True)
    contact4_name = models.CharField(max_length=120, blank=True)
    contact4_phone = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.code or self.id} - {self.name}"

    def save(self, *args, **kwargs):
        if not self.id:
            self.id = Counter.take("customer", Customer)
        numbering.stamp(self, "customer", kwargs)
        super().save(*args, **kwargs)
