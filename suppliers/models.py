from django.db import models

from core import numbering
from core.models import Counter


class AutoNumberMixin(models.Model):
    """Integer primary key issued from a named Counter (like the old id_no table), and the record's
    number (PAP-0001 …) from the numbering series of the same name."""

    counter_name = None
    code = models.CharField("No", max_length=24, unique=True, null=True, blank=True, editable=False)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self.pk:
            self.pk = Counter.take(self.counter_name, type(self))
        numbering.stamp(self, self.counter_name, kwargs)
        super().save(*args, **kwargs)


class ContactMixin(models.Model):
    name = models.CharField(max_length=200)
    place = models.CharField(max_length=120, blank=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    contact1_name = models.CharField(max_length=120, blank=True)
    contact1_phone = models.CharField(max_length=40, blank=True)
    contact2_name = models.CharField(max_length=120, blank=True)
    contact2_phone = models.CharField(max_length=40, blank=True)

    class Meta:
        abstract = True


class PaperCatalog(models.Model):
    """Known paper families and papers (old `paper` table: paper=family, dimension=paper)."""

    family = models.CharField(max_length=120)
    paper = models.CharField(max_length=120)

    class Meta:
        ordering = ["family", "paper"]
        unique_together = [("family", "paper")]
        verbose_name_plural = "paper catalog"

    def __str__(self):
        return f"{self.family} / {self.paper}"


class PaperSupplier(AutoNumberMixin, ContactMixin):
    counter_name = "paper_supplier"
    id = models.PositiveIntegerField(primary_key=True, editable=False)
    contact3_name = models.CharField(max_length=120, blank=True)
    contact3_phone = models.CharField(max_length=40, blank=True)
    contact4_name = models.CharField(max_length=120, blank=True)
    contact4_phone = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.id} - {self.name}"


class PaperProduct(AutoNumberMixin):
    """A paper sold by a supplier (old `suplier_paper` rows, product part)."""

    counter_name = "paper_product"
    id = models.PositiveIntegerField(primary_key=True, editable=False)
    supplier = models.ForeignKey(PaperSupplier, on_delete=models.CASCADE, related_name="products")
    family = models.CharField(max_length=120)
    paper = models.CharField(max_length=120)
    gsm = models.CharField("GSM", max_length=40, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.family} {self.paper} ({self.supplier.name})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.family and self.paper:
            PaperCatalog.objects.get_or_create(family=self.family, paper=self.paper)


class InkSupplier(AutoNumberMixin, ContactMixin):
    counter_name = "ink_supplier"
    id = models.PositiveIntegerField(primary_key=True, editable=False)
    family = models.CharField(max_length=120, blank=True)
    colour = models.CharField(max_length=120, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    avg_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.id} - {self.name}"


class PrintingProvider(AutoNumberMixin, ContactMixin):
    """Outside printing press with machine details and rate slabs (old `sup_printer`)."""

    counter_name = "printing_provider"
    SLABS = ["0001-1000", "1001-5000", "5001-10000", "10001-20000", "20000 +"]

    id = models.PositiveIntegerField(primary_key=True, editable=False)
    firm = models.CharField(max_length=150, blank=True)
    machine = models.CharField(max_length=150, blank=True)
    max_size = models.CharField(max_length=60, blank=True)
    min_size = models.CharField(max_length=60, blank=True)
    rate1_single = models.CharField("0001-1000 single demy", max_length=30, blank=True)
    rate1_double = models.CharField("0001-1000 double demy", max_length=30, blank=True)
    rate2_single = models.CharField("1001-5000 single demy", max_length=30, blank=True)
    rate2_double = models.CharField("1001-5000 double demy", max_length=30, blank=True)
    rate3_single = models.CharField("5001-10000 single demy", max_length=30, blank=True)
    rate3_double = models.CharField("5001-10000 double demy", max_length=30, blank=True)
    rate4_single = models.CharField("10001-20000 single demy", max_length=30, blank=True)
    rate4_double = models.CharField("10001-20000 double demy", max_length=30, blank=True)
    rate5_single = models.CharField("20000+ single demy", max_length=30, blank=True)
    rate5_double = models.CharField("20000+ double demy", max_length=30, blank=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.id} - {self.name}"


class MaterialSupplier(AutoNumberMixin):
    counter_name = "material_supplier"
    id = models.PositiveIntegerField(primary_key=True, editable=False)
    name = models.CharField(max_length=200)
    place = models.CharField(max_length=120, blank=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    product_name = models.CharField(max_length=150, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.id} - {self.name}"


class PaperSellingPrice(models.Model):
    """Standard selling price per sheet used by the Print Estimate calculator (old `paper_press_cost`)."""

    paper = models.CharField(max_length=120, unique=True)
    rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        ordering = ["paper"]

    def __str__(self):
        return f"{self.paper}: {self.rate}"
