from django.db import transaction
from rest_framework import serializers

from .models import (InkSupplier, MaterialSupplier, PaperCatalog, PaperProduct, PaperSellingPrice,
                     PaperSupplier, PrintingProvider)

CONTACT_FIELDS = ["contact1_name", "contact1_phone", "contact2_name", "contact2_phone"]
SUPPLIER_FIELDS = ["id", "code", "name", "place", "address", "phone"]
READ_ONLY = ["id", "code"]


class PaperSupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaperSupplier
        fields = SUPPLIER_FIELDS + CONTACT_FIELDS + [
            "contact3_name", "contact3_phone", "contact4_name", "contact4_phone"]
        read_only_fields = READ_ONLY


class PaperProductSerializer(serializers.ModelSerializer):
    """A paper product together with its supplier.

    POST with `supplier_id` adds the product to an existing supplier; without it
    the supplier fields create a new supplier (like the old Paper Supplier screen).
    """

    supplier_id = serializers.IntegerField(required=False, allow_null=True)
    supplier = PaperSupplierSerializer(required=False)

    class Meta:
        model = PaperProduct
        fields = ["id", "code", "supplier_id", "supplier", "family", "paper", "gsm", "unit", "cost", "note"]
        read_only_fields = READ_ONLY

    def validate(self, attrs):
        if self.instance is None:
            if not attrs.get("supplier_id") and not (attrs.get("supplier") or {}).get("name"):
                raise serializers.ValidationError({"supplier": "Enter the supplier name or pick an existing supplier."})
            if not attrs.get("family") or not attrs.get("paper"):
                raise serializers.ValidationError({"paper": "Family and paper are required."})
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["supplier_id"] = instance.supplier_id
        return data

    @transaction.atomic
    def create(self, validated_data):
        supplier_data = validated_data.pop("supplier", None) or {}
        supplier_id = validated_data.pop("supplier_id", None)
        if supplier_id:
            supplier = PaperSupplier.objects.filter(pk=supplier_id).first()
            if supplier is None:
                raise serializers.ValidationError({"supplier_id": "Supplier not found."})
        else:
            supplier = PaperSupplier.objects.create(**supplier_data)
        return PaperProduct.objects.create(supplier=supplier, **validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        supplier_data = validated_data.pop("supplier", None)
        validated_data.pop("supplier_id", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        instance.save()
        if supplier_data:
            for key, value in supplier_data.items():
                setattr(instance.supplier, key, value)
            instance.supplier.save()
        return instance


class PaperProductRowSerializer(serializers.ModelSerializer):
    """Flat row for the Paper Suppliers list."""

    supplier_id = serializers.IntegerField(source="supplier.id")
    supplier_code = serializers.CharField(source="supplier.code", allow_null=True)
    name = serializers.CharField(source="supplier.name")
    phone = serializers.CharField(source="supplier.phone")

    class Meta:
        model = PaperProduct
        fields = ["supplier_id", "supplier_code", "name", "phone", "id", "code", "family", "paper", "gsm", "unit", "cost", "note"]


class PaperCatalogSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaperCatalog
        fields = ["id", "family", "paper"]


class InkSupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = InkSupplier
        fields = SUPPLIER_FIELDS + CONTACT_FIELDS + ["family", "colour", "unit", "avg_cost", "note"]
        read_only_fields = READ_ONLY


class PrintingProviderSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrintingProvider
        fields = SUPPLIER_FIELDS + CONTACT_FIELDS + [
            "firm", "machine", "max_size", "min_size",
            "rate1_single", "rate1_double", "rate2_single", "rate2_double", "rate3_single",
            "rate3_double", "rate4_single", "rate4_double", "rate5_single", "rate5_double", "note",
        ]
        read_only_fields = READ_ONLY


class MaterialSupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = MaterialSupplier
        fields = ["id", "code", "name", "place", "address", "phone", "product_name", "unit", "rate"]
        read_only_fields = READ_ONLY


class PaperSellingPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaperSellingPrice
        fields = ["id", "paper", "rate"]
        extra_kwargs = {"paper": {"validators": []}}  # upsert handled in the view
