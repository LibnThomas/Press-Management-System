import json
from datetime import timedelta

from django.apps import apps
from django.core import serializers as django_serializers
from django.db import transaction
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from billing.models import Invoice
from orders.api import order_queryset
from orders.models import Order
from orders.serializers import OrderRowSerializer

from .api_utils import IsAdminRole, IsOffice, error
from .models import CompanyProfile

ACTIVE = ["pending", "processing"]


class DashboardAPI(APIView):
    """Counters for the dashboard tiles and the delivery-date notifications panel."""

    permission_classes = [IsOffice]

    def get(self, request):
        today = timezone.localdate()
        active = Order.objects.filter(is_quote=False, status__in=ACTIVE)
        upcoming = []
        for offset in range(2, 7):
            day = today + timedelta(days=offset)
            upcoming.append({"label": f"On {day.strftime('%A')}", "date": day,
                             "count": active.filter(delivery_date=day).count()})
        counts = {key: order_queryset(key).count() for key in
                  ("in_production", "completed_undelivered", "delivered_not_billed", "unattended", "finished")}
        pending_bills = Invoice.objects.filter(status=Invoice.STATUS_PENDING).aggregate(n=Count("number"),
                                                                                         amount=Sum("total"))
        return Response({
            "notifications": {
                "exceeded": active.filter(delivery_date__lt=today).count(),
                "today": active.filter(delivery_date=today).count(),
                "tomorrow": active.filter(delivery_date=today + timedelta(days=1)).count(),
                "upcoming": upcoming,
                "total": active.count(),
            },
            "counts": counts,
            "quotes": Order.objects.filter(is_quote=True).count(),
            "pending_bills": pending_bills["n"] or 0,
            "pending_amount": pending_bills["amount"] or 0,
            "due_soon": OrderRowSerializer(
                active.filter(delivery_date__lte=today + timedelta(days=1)).order_by("delivery_date")[:8],
                many=True).data,
        })


REPORTS = {
    "work_orders": "all",
    "pending_works": "pending_works",
    "finished_not_delivered": "completed_undelivered",
    "delivered_not_billed": "delivered_not_billed",
    "not_attended": "unattended",
}
REPORT_TITLES = {
    "work_orders": "Work Orders",
    "pending_works": "Pending Works",
    "finished_not_delivered": "Finished Not Delivered",
    "delivered_not_billed": "Delivered Not Billed",
    "not_attended": "Not Attended",
}


class OrderReportAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request, report):
        if report not in REPORTS:
            return error("Unknown report.", 404)
        qs = order_queryset(REPORTS[report]).order_by("delivery_date", "id")
        return Response({"title": REPORT_TITLES[report], "generated_on": timezone.localdate(),
                         "results": OrderRowSerializer(qs, many=True).data})


class InvoiceReportAPI(APIView):
    """Billing report between two dates (old Invoice Report: Finished / Pending buttons)."""

    permission_classes = [IsOffice]

    def get(self, request):
        from billing.api import _parse_date
        date_from = _parse_date(request.query_params.get("date_from")) or timezone.localdate().replace(day=1)
        date_to = _parse_date(request.query_params.get("date_to")) or timezone.localdate()
        status = request.query_params.get("status", "paid")
        qs = Invoice.objects.filter(date__gte=date_from, date__lte=date_to)
        if status in ("paid", "pending", "draft"):
            qs = qs.filter(status=status)
        rows = [{"number": i.number, "date": i.date, "customer_name": i.customer_name, "total": i.total,
                 "status": i.get_status_display()} for i in qs.order_by("date", "number")]
        return Response({"date_from": date_from, "date_to": date_to, "status": status, "results": rows,
                         "total": sum((r["total"] for r in rows), 0)})


class CompanyProfileSerializer(serializers.ModelSerializer):
    logo_url = serializers.CharField(read_only=True)
    icon_url = serializers.CharField(read_only=True)
    has_logo = serializers.SerializerMethodField()
    has_icon = serializers.SerializerMethodField()

    class Meta:
        model = CompanyProfile
        exclude = ["id", "logo", "logo_type", "icon", "icon_type", "images_updated"]

    def get_has_logo(self, obj):
        return bool(obj.logo_type)

    def get_has_icon(self, obj):
        return bool(obj.icon_type)


# pictures that may be uploaded: checked by their first bytes, not by the file name
IMAGE_SIGNATURES = [
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
]
MAX_IMAGE_BYTES = 2 * 1024 * 1024
IMAGE_KINDS = {"logo": "Company logo", "icon": "Browser tab icon"}


def image_type(data):
    for signature, content_type in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return content_type
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class CompanyImageAPI(APIView):
    """POST a picture (form field "file") to replace the logo or the browser tab icon;
    DELETE to go back to the built-in picture. Used on the Settings & Backup page."""

    permission_classes = [IsAdminRole]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, kind):
        if kind not in IMAGE_KINDS:
            return error("Unknown picture.", 404)
        upload = request.FILES.get("file")
        if not upload:
            return error("Choose a picture to upload.")
        if upload.size > MAX_IMAGE_BYTES:
            return error("The picture is too large. Please use one under 2 MB.")
        data = upload.read()
        content_type = image_type(data)
        if content_type is None:
            return error("Please upload a PNG, JPG, GIF or WebP picture.")
        company = CompanyProfile.get()
        setattr(company, kind, data)
        setattr(company, kind + "_type", content_type)
        company.images_updated = timezone.now()
        company.save()
        return Response(dict(CompanyProfileSerializer(company).data, detail=f"{IMAGE_KINDS[kind]} updated."))

    def delete(self, request, kind):
        if kind not in IMAGE_KINDS:
            return error("Unknown picture.", 404)
        company = CompanyProfile.get()
        setattr(company, kind, None)
        setattr(company, kind + "_type", "")
        company.images_updated = timezone.now()
        company.save()
        return Response(dict(CompanyProfileSerializer(company).data,
                             detail=f"{IMAGE_KINDS[kind]} set back to the original picture."))


class CompanyProfileAPI(APIView):
    def get_permissions(self):
        return [IsAdminRole()] if self.request.method != "GET" else super().get_permissions()

    def get(self, request):
        return Response(CompanyProfileSerializer(CompanyProfile.get()).data)

    def put(self, request):
        serializer = CompanyProfileSerializer(CompanyProfile.get(), data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


BACKUP_MODELS = [
    "core.Counter", "core.CompanyProfile", "auth.User", "accounts.Employee", "customers.Customer",
    "suppliers.PaperCatalog", "suppliers.PaperSupplier", "suppliers.PaperProduct", "suppliers.InkSupplier",
    "suppliers.PrintingProvider", "suppliers.MaterialSupplier", "suppliers.PaperSellingPrice",
    "orders.Order", "orders.PrintSection", "orders.WorkLog", "orders.Delivery", "orders.DeliveryEntry",
    "billing.Invoice", "billing.InvoiceItem", "billing.Estimate", "billing.EstimateItem",
]


class BackupAPI(APIView):
    """Download every record as one JSON file (replaces SQL Server BACKUP DATABASE)."""

    permission_classes = [IsAdminRole]

    def get(self, request):
        objects = []
        for label in BACKUP_MODELS:
            model = apps.get_model(label)
            qs = model.objects.all()
            if label == "auth.User":
                qs = qs.filter(master_account__isnull=True)  # the master login is never in a backup
            objects.extend(qs)
        payload = django_serializers.serialize("json", objects, indent=1,
                                               fields=None, use_natural_foreign_keys=False)
        stamp = timezone.localtime().strftime("%Y-%m-%d_%H%M")
        response = HttpResponse(payload, content_type="application/json")
        response["Content-Disposition"] = f'attachment; filename="press_backup_{stamp}.json"'
        return response


def reset_sequences(models):
    """After restoring records with their own numbers, move PostgreSQL's counters past them."""
    from django.core.management.color import no_style
    from django.db import connection

    with connection.cursor() as cursor:
        for sql in connection.ops.sequence_reset_sql(no_style(), models):
            cursor.execute(sql)


class RestoreAPI(APIView):
    """Upload a backup file: all current data is replaced by the backup's content."""

    permission_classes = [IsAdminRole]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        upload = request.FILES.get("file")
        if not upload:
            return error("Choose a backup file (.json) to restore.")
        try:
            raw = upload.read().decode("utf-8")
            json.loads(raw)
            objects = list(django_serializers.deserialize("json", raw))
        except Exception as exc:  # noqa: BLE001 - report any parse problem to the user
            return error(f"This is not a valid backup file ({exc}).")
        if not any(obj.object._meta.label == "auth.User" for obj in objects):
            return error("The backup has no user accounts; restoring it would lock everyone out.")
        current_user = request.user.username
        User = apps.get_model("auth.User")
        master = User.objects.filter(master_account__isnull=False).first()
        if master is not None:
            # the master login is kept as it is: no login in the backup may take its name or number
            backup_users = [o for o in objects if o.object._meta.label == "auth.User"]
            if any(o.object.username.lower() == master.username.lower() for o in backup_users):
                return error(f"The backup has a login named '{master.username}', which is the master login's name. "
                             "Nothing was restored.")
            taken = {o.object.pk for o in backup_users} | {master.pk}
            next_pk = max(taken) + 1
            moved = {}
            for o in backup_users:
                if o.object.pk == master.pk:
                    moved[o.object.pk] = next_pk
                    o.object.pk = o.object.id = next_pk
                    next_pk += 1
            if moved:
                for o in objects:
                    for field in ("user_id", "recorded_by_id"):
                        if getattr(o.object, field, None) in moved:
                            setattr(o.object, field, moved[getattr(o.object, field)])
        with transaction.atomic():
            for label in reversed(BACKUP_MODELS):
                qs = apps.get_model(label).objects.all()
                if label == "auth.User":
                    qs = qs.filter(master_account__isnull=True)
                qs.delete()
            for obj in objects:
                obj.save()
            reset_sequences([apps.get_model(label) for label in BACKUP_MODELS])
        restored_user = apps.get_model("auth.User").objects.filter(username=current_user).first()
        message = "Database restored successfully."
        if restored_user is None:
            message += " Your login is not in this backup; please log in again with an account from the backup."
        return Response({"detail": message, "records": len(objects)})

