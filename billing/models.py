from decimal import Decimal

from django.db import models
from django.utils import timezone

from core.api_utils import amount_in_words
from core.models import Counter


class Invoice(models.Model):
    """GST tax invoice (old `bill` table, header part)."""

    STATUS_DRAFT = "draft"
    STATUS_PENDING = "pending"
    STATUS_PAID = "paid"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_PENDING, "Payment Pending"),
        (STATUS_PAID, "Paid"),
    ]

    number = models.PositiveIntegerField("Invoice no", primary_key=True, editable=False)
    date = models.DateField(default=timezone.localdate)
    customer = models.ForeignKey(
        "customers.Customer", on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices"
    )
    customer_name = models.CharField(max_length=200)
    customer_address = models.TextField(blank=True)
    customer_phone = models.CharField(max_length=40, blank=True)
    customer_email = models.CharField(max_length=150, blank=True)
    customer_gstin = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total_tax = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    amount_in_words = models.CharField(max_length=300, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-number"]

    def __str__(self):
        return f"Invoice {self.number}"

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = Counter.take("invoice", Invoice, "number")
        super().save(*args, **kwargs)

    @property
    def cgst(self):
        return (self.total_tax / 2).quantize(Decimal("0.01"))

    @property
    def sgst(self):
        return (self.total_tax / 2).quantize(Decimal("0.01"))

    def recalculate(self):
        """Grand total, tax summary and amount in words (old totalbillamount)."""
        agg = self.items.aggregate(total=models.Sum("net_amount"), tax=models.Sum("tax_amount"))
        self.total = agg["total"] or Decimal("0")
        self.total_tax = agg["tax"] or Decimal("0")
        self.amount_in_words = f"{amount_in_words(self.total)} RUPEES ONLY"
        self.save(update_fields=["total", "total_tax", "amount_in_words", "updated_at"])


class InvoiceItem(models.Model):
    """One billed line: a work order or an instant ("CP") item (old `bill` rows)."""

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")
    order = models.OneToOneField(
        "orders.Order", on_delete=models.SET_NULL, null=True, blank=True, related_name="invoice_item"
    )
    reference = models.CharField("Order no", max_length=30)
    item_name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    hsn_code = models.CharField("HSN code", max_length=20, blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    tax_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    net_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.invoice_id}: {self.item_name}"

    def compute(self):
        """tax = round(value * tax% / 100); net = value + tax (old taxcalc)."""
        self.tax_amount = (self.value * self.tax_percent / 100).quantize(Decimal("1"))
        self.net_amount = self.value + self.tax_amount


class Estimate(models.Model):
    """Quick price estimate for a party (old `estimate` table) - 'This is not an Invoice'."""

    party_name = models.CharField(max_length=200)
    date = models.DateField(default=timezone.localdate)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"Estimate {self.id} - {self.party_name}"

    def recalculate(self):
        self.total = self.items.aggregate(t=models.Sum("amount"))["t"] or Decimal("0")
        self.save(update_fields=["total"])


class EstimateItem(models.Model):
    estimate = models.ForeignKey(Estimate, on_delete=models.CASCADE, related_name="items")
    product_name = models.CharField(max_length=200)
    quantity = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]


class InstantCounter:
    """Reference numbers for instant ("free concept") bill items: CP1, CP2, ..."""

    NAME = "instant_bill"

    @classmethod
    def peek(cls):
        return f"CP{Counter.peek(cls.NAME)}"

    @classmethod
    def take(cls):
        return f"CP{Counter.take(cls.NAME)}"
