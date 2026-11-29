from django.db import models, transaction


class Counter(models.Model):
    """Running number generator (replaces the `id_no` table of the desktop app).

    Each document type (customer, order, invoice, ...) has its own counter so
    the next number can be shown on screen before the record is saved, exactly
    like the original application did.
    """

    name = models.CharField(max_length=50, primary_key=True)
    next_value = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name}: {self.next_value}"

    @classmethod
    def peek(cls, name, model=None, field="pk"):
        """Return the number that will be issued next (without consuming it)."""
        counter, _ = cls.objects.get_or_create(name=name)
        value = counter.next_value
        if model is not None:
            value = max(value, cls._max_existing(model, field) + 1)
        return value

    @classmethod
    def take(cls, name, model=None, field="pk"):
        """Atomically issue the next number."""
        with transaction.atomic():
            counter, _ = cls.objects.select_for_update().get_or_create(name=name)
            value = counter.next_value
            if model is not None:
                value = max(value, cls._max_existing(model, field) + 1)
            counter.next_value = value + 1
            counter.save(update_fields=["next_value"])
            return value

    @staticmethod
    def _max_existing(model, field):
        agg = model.objects.aggregate(m=models.Max(field))
        return int(agg["m"] or 0)


class CompanyProfile(models.Model):
    """Business details printed on work orders, invoices and estimates."""

    name = models.CharField(max_length=150, default="Cherupushpam Offset Printers")
    tagline = models.CharField(max_length=150, default="Inking your thinking")
    address = models.CharField(max_length=255, default="Assisi Jn, Aluva - 683101, Kerala, India")
    phone = models.CharField(max_length=100, default="0484 2621546")
    email = models.CharField(max_length=150, default="cherupushpampress@gmail.com")
    website = models.CharField(max_length=150, default="cherupushpampress.com")
    gstin = models.CharField(max_length=30, default="32AABTL0112H1ZD")
    state = models.CharField(max_length=60, default="Kerala / 32")
    place_of_supply = models.CharField(max_length=60, default="Kerala")
    bank_account_name = models.CharField(max_length=150, default="Cherupushpam Offset Printers")
    bank_name = models.CharField(max_length=150, default="Catholic Syrian Bank")
    bank_account_no = models.CharField(max_length=60, default="0002-02892233-195001")
    bank_branch_ifsc = models.CharField(max_length=100, default="Aluva, CSBK0000002")
    invoice_footer = models.CharField(
        max_length=200, default="One-stop Service Providers in Multi Colour Offset Printing"
    )
    invoice_slogan = models.CharField(max_length=100, default="Quality | Timing | Low price")
    # pictures uploaded on the Settings & Backup page (empty = the built-in pictures are used)
    logo = models.BinaryField(null=True, blank=True, editable=False)
    logo_type = models.CharField(max_length=30, blank=True, default="")
    icon = models.BinaryField(null=True, blank=True, editable=False)
    icon_type = models.CharField(max_length=30, blank=True, default="")
    images_updated = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "company profile"
        verbose_name_plural = "company profile"

    def __str__(self):
        return self.name

    @classmethod
    def get(cls):
        # the pictures themselves are only read when they are shown (see core.views.company_image)
        obj = cls.objects.defer("logo", "icon").first()
        if obj is None:
            obj = cls.objects.create()
        return obj

    def _version(self):
        return int(self.images_updated.timestamp()) if self.images_updated else 0

    @property
    def logo_url(self):
        """The company logo: the uploaded one, or the built-in picture."""
        from django.templatetags.static import static
        return f"/company/logo/?v={self._version()}" if self.logo_type else static("img/logo.png")

    @property
    def icon_url(self):
        """Browser tab icon: the uploaded icon, else the uploaded logo, else the built-in icon."""
        from django.templatetags.static import static
        if self.icon_type or self.logo_type:
            return f"/company/icon/?v={self._version()}"
        return static("img/favicon.png")


class ModuleSetting(models.Model):
    """On / off switch for one module (see core/modules.py). Only the master login can change it.

    A module without a row here is on.
    """

    key = models.CharField(max_length=40, primary_key=True)
    enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return f"{self.key}: {'on' if self.enabled else 'off'}"
