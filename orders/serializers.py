from django.db import transaction
from rest_framework import serializers

from core import numbering
from customers.models import Customer

from .models import Delivery, DeliveryEntry, Order, PrintSection, WorkLog

MAGAZINE_SECTIONS = ["cover", "inner_colour", "inner_bw"]
SECTION_FIELDS = ["section", "paper", "paper_family", "sheets", "reams", "supplier", "printing_press",
                  "press_format", "forms", "plates", "work_turn"]


class PrintSectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrintSection
        fields = SECTION_FIELDS


class OrderSerializer(serializers.ModelSerializer):
    """Full work order / quote, including its print sections."""

    sections = PrintSectionSerializer(many=True, required=False)
    customer = serializers.PrimaryKeyRelatedField(queryset=Customer.objects.all(), required=False, allow_null=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    customer_code = serializers.CharField(source="customer.code", read_only=True, default=None)

    class Meta:
        model = Order
        fields = [
            "id", "code", "quote_code", "kind", "kind_display", "is_quote", "customer", "customer_code",
            "customer_name", "customer_address",
            "customer_phone", "customer_email", "job_title", "order_date", "delivery_date", "copies", "rate",
            "total", "description", "finish_format", "inks", "operations", "status", "status_display",
            "payment_status", "dtp_status", "printing_status", "binding_status", "delivery_status",
            "sections", "created_at",
        ]
        read_only_fields = ["id", "code", "quote_code", "status", "payment_status", "dtp_status", "printing_status",
                            "binding_status", "delivery_status", "created_at"]

    def validate_operations(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("Operations must be a list.")
        return [str(v) for v in value if str(v).strip()]

    def validate(self, attrs):
        instance = self.instance
        if not (attrs.get("customer_name") or (instance and instance.customer_name)):
            raise serializers.ValidationError({"customer_name": "Select or enter the customer."})
        if not (attrs.get("job_title") or (instance and instance.job_title)):
            raise serializers.ValidationError({"job_title": "Enter the job title."})
        if instance is not None and not instance.is_quote and attrs.get("is_quote"):
            raise serializers.ValidationError({"is_quote": "A placed order cannot be turned back into a quote."})
        kind = attrs.get("kind") or (instance.kind if instance else Order.KIND_STANDARD)
        allowed = MAGAZINE_SECTIONS if kind == Order.KIND_MAGAZINE else ["main"]
        for section in attrs.get("sections", []):
            if section.get("section") not in allowed:
                raise serializers.ValidationError({"sections": f"Section '{section.get('section')}' is not valid here."})
        return attrs

    def _fill_customer(self, validated_data):
        customer = validated_data.get("customer")
        if customer:
            validated_data.setdefault("customer_name", customer.name)
            for src, dst in (("address", "customer_address"), ("phone", "customer_phone"),
                             ("email", "customer_email")):
                if not validated_data.get(dst):
                    validated_data[dst] = getattr(customer, src)

    def _save_sections(self, order, sections):
        kind_sections = MAGAZINE_SECTIONS if order.kind == Order.KIND_MAGAZINE else ["main"]
        given = {s["section"]: s for s in sections}
        for name in kind_sections:
            data = {k: v for k, v in given.get(name, {}).items() if k != "section"}
            PrintSection.objects.update_or_create(order=order, section=name, defaults=data)
        PrintSection.objects.filter(order=order).exclude(section__in=kind_sections).delete()

    @transaction.atomic
    def create(self, validated_data):
        sections = validated_data.pop("sections", [])
        self._fill_customer(validated_data)
        order = Order.objects.create(**validated_data)
        self._save_sections(order, sections)
        return order

    @transaction.atomic
    def update(self, instance, validated_data):
        sections = validated_data.pop("sections", None)
        self._fill_customer(validated_data)
        placing = instance.is_quote and validated_data.get("is_quote") is False
        for key, value in validated_data.items():
            setattr(instance, key, value)
        if placing:
            # quote becomes a real order: production starts from scratch, and it gets a work order
            # number (WO-…); the quote's number (QT-…) is kept with it
            instance.status = "pending"
            instance.quote_code = instance.code or ""
            instance.code = numbering.issue("order")
        instance.save()
        if sections is not None:
            self._save_sections(instance, sections)
        return instance


class OrderRowSerializer(serializers.ModelSerializer):
    """Compact row for lists and grids."""

    status_display = serializers.CharField(source="get_status_display", read_only=True)
    payment_status_display = serializers.CharField(source="get_payment_status_display", read_only=True)
    dtp_status_display = serializers.CharField(source="get_dtp_status_display", read_only=True)
    printing_status_display = serializers.CharField(source="get_printing_status_display", read_only=True)
    binding_status_display = serializers.CharField(source="get_binding_status_display", read_only=True)
    delivery_status_display = serializers.CharField(source="get_delivery_status_display", read_only=True)
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    customer_code = serializers.CharField(source="customer.code", read_only=True, default=None)

    class Meta:
        model = Order
        fields = [
            "id", "code", "quote_code", "kind", "kind_display", "is_quote", "customer", "customer_code",
            "customer_name", "customer_phone",
            "customer_address", "job_title", "order_date", "delivery_date", "copies", "total", "description",
            "status", "status_display", "payment_status", "payment_status_display", "dtp_status",
            "dtp_status_display", "printing_status", "printing_status_display", "binding_status",
            "binding_status_display", "delivery_status", "delivery_status_display",
        ]


class WorkLogSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    employee_id = serializers.IntegerField(source="employee.id", read_only=True, default=None)
    employee_code = serializers.CharField(source="employee.code", read_only=True, default=None)
    job_title = serializers.CharField(source="order.job_title", read_only=True)
    order_code = serializers.CharField(source="order.code", read_only=True, default=None)

    class Meta:
        model = WorkLog
        fields = ["id", "order", "order_code", "job_title", "section", "employee_id", "employee_code", "employee_name", "status",
                  "status_display", "started_at", "finished_at"]


class DeliveryEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryEntry
        fields = ["id", "date", "copies", "created_at"]


class DeliverySerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    entries = DeliveryEntrySerializer(many=True, read_only=True)

    class Meta:
        model = Delivery
        fields = ["total_copies", "delivered_copies", "balance_copies", "last_delivered_on", "status",
                  "status_display", "entries"]
