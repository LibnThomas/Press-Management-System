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


class NumberFormat(models.Model):
    """How the numbers of one kind of record look, e.g. INV-0012 or CUS-0005 (set by the master login).

    A record's number is written on it when it is made, so changing the format later only changes
    the numbers of new records (see core.numbering).
    """

    key = models.CharField(max_length=30, primary_key=True)
    prefix = models.CharField(max_length=8)
    separator = models.CharField(max_length=1, blank=True, default="-")
    digits = models.PositiveSmallIntegerField(default=4)
    next_number = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return f"{self.key}: {self.format(self.next_number)}"

    def format(self, number):
        return f"{self.prefix}{self.separator}{int(number):0{int(self.digits)}d}"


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
    # pictures uploaded on the Settings page (empty = the built-in pictures are used)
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
        return f"/company/logo/?v={self._version()}" if self.logo_type else builtin_image("logo.png")

    @property
    def icon_url(self):
        """Browser tab icon: the uploaded icon, else the uploaded logo, else the built-in icon."""
        if self.icon_type or self.logo_type:
            return f"/company/icon/?v={self._version()}"
        return builtin_image("favicon.png")

    @property
    def touch_icon_url(self):
        """Home-screen icon for phones (Add to Home Screen): the uploaded icon / logo, else the built-in one."""
        if self.icon_type or self.logo_type:
            return f"/company/icon/?v={self._version()}"
        return builtin_image("apple-touch-icon.png")


# Raise this when the pictures in static/img (logo, icons, link preview) change, so browsers
# and phones fetch the new ones instead of showing the copies they kept.
BUILTIN_IMAGES_VERSION = 2


def builtin_image(name):
    """Address of a built-in picture in static/img, e.g. builtin_image("logo.png")."""
    from django.templatetags.static import static
    return f"{static('img/' + name)}?v={BUILTIN_IMAGES_VERSION}"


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


class SystemConfig(models.Model):
    """Settings that belong to this installation (only the master login changes them).

    One row only. Kept as it is when a database backup is restored.
    """

    theme = models.CharField(max_length=30, default="purple")
    # the master's own colours, used when theme == "custom" (#rrggbb)
    custom_sidebar = models.CharField(max_length=7, default="#4a1463")
    custom_primary = models.CharField(max_length=7, default="#8e24aa")
    custom_accent = models.CharField(max_length=7, default="#d81b60")
    # identifies this system for renewal codes (made once, shown on the Subscription page)
    install_id = models.CharField(max_length=20, blank=True, default="")
    backup_dir = models.CharField(max_length=500, blank=True, default="",
                                  help_text="Folder for the monthly / yearly database backups (empty = default).")
    monthly_backups = models.BooleanField(default=True)
    yearly_backups = models.BooleanField(default=True)
    last_backup_at = models.DateTimeField(null=True, blank=True)
    last_backup_file = models.CharField(max_length=500, blank=True, default="")
    last_backup_error = models.TextField(blank=True, default="")

    class Meta:
        verbose_name = "system settings"
        verbose_name_plural = "system settings"

    def __str__(self):
        return "System settings"

    @classmethod
    def get(cls):
        obj = cls.objects.filter(pk=1).first()
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
        if not obj.install_id:
            from .renewal_codes import new_install_id
            obj.install_id = new_install_id()
            obj.save(update_fields=["install_id"])
        return obj


class Subscription(models.Model):
    """Renewal (expiry) date of this installation. One row only.

    Empty date = no expiry. After the date passes there are SUBSCRIPTION_GRACE_DAYS days of
    warnings (cool-off); after that the system is locked except for reports, printing,
    read-only lists and the renewal page (see core/subscription.py).
    """

    expires_on = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "subscription"
        verbose_name_plural = "subscription"

    def __str__(self):
        return f"Subscription till {self.expires_on or 'no expiry'}"

    @classmethod
    def get(cls):
        obj = cls.objects.filter(pk=1).first()
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class SubscriptionLog(models.Model):
    """Every change of the renewal date: who, how and when."""

    SOURCES = [
        ("install", "Install (.env)"),
        ("code", "Renewal code"),
        ("master", "Master login"),
        ("api", "Renewal API"),  # earlier way of renewing, kept for old history lines
    ]

    changed_at = models.DateTimeField(auto_now_add=True)
    username = models.CharField(max_length=150, blank=True, default="")
    source = models.CharField(max_length=10, choices=SOURCES)
    old_date = models.DateField(null=True, blank=True)
    new_date = models.DateField(null=True, blank=True)
    url = models.CharField(max_length=1000, blank=True, default="")
    code = models.CharField(max_length=40, blank=True, default="", db_index=True)  # a renewal code works once
    note = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["-changed_at", "-id"]

    def __str__(self):
        return f"{self.changed_at:%Y-%m-%d} {self.source}: {self.old_date} -> {self.new_date}"
