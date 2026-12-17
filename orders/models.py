from django.conf import settings
from django.db import models
from django.utils import timezone

from core import numbering
from core.models import Counter

PENDING = "pending"
STARTED = "started"
FINISHED = "finished"
PARTIAL = "partial"

STAGE_CHOICES = [
    (PENDING, "Pending"),
    (STARTED, "Work Started"),
    (FINISHED, "Finished"),
]
DELIVERY_CHOICES = [
    (PENDING, "Pending"),
    (PARTIAL, "Some Copies Delivered"),
    (FINISHED, "Finished"),
]
ORDER_STATUS_CHOICES = [
    (PENDING, "Pending"),
    ("processing", "Processing"),
    ("admin", "Finished by Admin"),
    (FINISHED, "Finished"),
]

OPERATIONS = [
    "DTP", "Design", "CTP", "Folding", "Centre Stapling", "Stitching", "Perforation", "Numbering",
    "Lamination Glossy", "Lamination Matte", "File Making", "Perfect Binding", "Rexine Binding",
    "Card Binding", "Spiral Binding", "Padding", "Scoring", "Cut & Pack",
]
INKS = ["1+0", "1+1", "2+0", "2+1", "2+2", "3+0", "3+1", "3+2", "3+3", "4+0", "4+1", "4+2", "4+3", "4+4"]
PLATES = ["1 Set", "2 Set", "3 Set", "4 Set", "Old Set"]
WORK_TURN = ["Yes", "No"]


class Order(models.Model):
    """A work order or a quote (old `orderdetails` + `invoice`/`quotes` + magazine tables).

    Standard orders have one print section ("main"); magazine orders have
    three ("cover", "inner_colour", "inner_bw").
    """

    KIND_STANDARD = "standard"
    KIND_MAGAZINE = "magazine"
    KIND_CHOICES = [(KIND_STANDARD, "Work Order"), (KIND_MAGAZINE, "Magazine")]

    id = models.PositiveIntegerField("Work order no", primary_key=True, editable=False)
    code = models.CharField("No", max_length=24, unique=True, null=True, blank=True, editable=False)  # WO-0031, or QT-0007 for a quote
    quote_code = models.CharField("From quote", max_length=24, blank=True, editable=False)  # a placed quote's QT number
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=KIND_STANDARD)
    is_quote = models.BooleanField(default=False)

    customer = models.ForeignKey(
        "customers.Customer", on_delete=models.SET_NULL, null=True, blank=True, related_name="orders"
    )
    customer_name = models.CharField(max_length=200)
    customer_address = models.TextField(blank=True)
    customer_phone = models.CharField(max_length=40, blank=True)
    customer_email = models.CharField(max_length=150, blank=True)

    job_title = models.CharField(max_length=200)
    order_date = models.DateField(default=timezone.localdate)
    delivery_date = models.DateField(null=True, blank=True)
    copies = models.PositiveIntegerField(default=0)
    rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    description = models.TextField(blank=True)

    finish_format = models.CharField(max_length=120, blank=True)
    inks = models.CharField(max_length=20, blank=True)
    operations = models.JSONField(default=list, blank=True)

    status = models.CharField(max_length=12, choices=ORDER_STATUS_CHOICES, default=PENDING)
    payment_status = models.CharField(max_length=12, choices=STAGE_CHOICES, default=PENDING)
    dtp_status = models.CharField(max_length=12, choices=STAGE_CHOICES, default=PENDING)
    printing_status = models.CharField(max_length=12, choices=STAGE_CHOICES, default=PENDING)
    binding_status = models.CharField(max_length=12, choices=STAGE_CHOICES, default=PENDING)
    delivery_status = models.CharField(max_length=12, choices=DELIVERY_CHOICES, default=PENDING)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.code or self.id} {self.job_title}"

    def save(self, *args, **kwargs):
        if not self.id:
            self.id = Counter.take("order", Order)
        numbering.stamp(self, "quote" if self.is_quote else "order", kwargs)
        super().save(*args, **kwargs)

    @property
    def is_active(self):
        return self.status in (PENDING, "processing")

    def check_completed(self):
        """Mark the order Finished once every stage is done (old main.workfinish)."""
        stages = [self.payment_status, self.dtp_status, self.printing_status, self.binding_status,
                  self.delivery_status]
        if all(s == FINISHED for s in stages) and self.status in ("processing", "admin"):
            self.status = FINISHED
            self.save(update_fields=["status", "updated_at"])
            return True
        return False


class PrintSection(models.Model):
    """Paper & print specification of an order (or of one part of a magazine)."""

    SECTION_CHOICES = [
        ("main", "Main"),
        ("cover", "Cover Page"),
        ("inner_colour", "Inner Colour"),
        ("inner_bw", "Inner B & W"),
    ]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="sections")
    section = models.CharField(max_length=20, choices=SECTION_CHOICES, default="main")
    paper = models.CharField(max_length=120, blank=True)
    paper_family = models.CharField(max_length=120, blank=True)
    sheets = models.CharField("No. of sheets", max_length=40, blank=True)
    reams = models.CharField("No. of reams", max_length=40, blank=True)
    supplier = models.CharField(max_length=200, blank=True)
    printing_press = models.CharField(max_length=200, blank=True)
    press_format = models.CharField(max_length=120, blank=True)
    forms = models.CharField(max_length=40, blank=True)
    plates = models.CharField(max_length=20, blank=True)
    work_turn = models.CharField("Work & turn", max_length=10, blank=True)

    class Meta:
        unique_together = [("order", "section")]
        ordering = ["id"]

    def __str__(self):
        return f"{self.order_id} {self.section}"


class WorkLog(models.Model):
    """Who took a job in DTP / Printing / Binding and when (old *_work_list tables)."""

    SECTION_CHOICES = [("dtp", "DTP"), ("printing", "Printing"), ("binding", "Binding")]
    STATUS_CHOICES = [(STARTED, "Work Started"), (FINISHED, "Work Finished")]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="work_logs")
    section = models.CharField(max_length=10, choices=SECTION_CHOICES)
    employee = models.ForeignKey(
        "accounts.Employee", on_delete=models.SET_NULL, null=True, blank=True, related_name="work_logs"
    )
    employee_name = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STARTED)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("order", "section")]
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.order_id} {self.section} {self.status}"


class Delivery(models.Model):
    """Delivery progress of an order (old `delivery` table) plus a log of each hand-over."""

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="delivery")
    total_copies = models.PositiveIntegerField(default=0)
    delivered_copies = models.PositiveIntegerField(default=0)
    balance_copies = models.PositiveIntegerField(default=0)
    last_delivered_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=DELIVERY_CHOICES, default=PENDING)

    class Meta:
        verbose_name_plural = "deliveries"

    def __str__(self):
        return f"Delivery of #{self.order_id}"


class DeliveryEntry(models.Model):
    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="entries")
    date = models.DateField(default=timezone.localdate)
    copies = models.PositiveIntegerField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "delivery entries"
