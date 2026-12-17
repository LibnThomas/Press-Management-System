from rest_framework import serializers

from .models import Estimate, EstimateItem, Invoice, InvoiceItem


class InvoiceItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceItem
        fields = ["id", "order", "reference", "item_name", "description", "hsn_code", "quantity", "rate",
                  "value", "tax_percent", "tax_amount", "net_amount"]
        read_only_fields = ["id", "order", "reference", "tax_amount", "net_amount"]


class InvoiceSerializer(serializers.ModelSerializer):
    items = InvoiceItemSerializer(many=True, read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    cgst = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    sgst = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    customer_code = serializers.CharField(source="customer.code", read_only=True, default=None)

    class Meta:
        model = Invoice
        fields = ["number", "code", "date", "customer", "customer_code", "customer_name", "customer_address", "customer_phone",
                  "customer_email", "customer_gstin", "status", "status_display", "total", "total_tax", "cgst",
                  "sgst", "amount_in_words", "paid_on", "items"]
        read_only_fields = ["number", "code", "status", "total", "total_tax", "amount_in_words", "paid_on"]


class InvoiceRowSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    customer_code = serializers.CharField(source="customer.code", read_only=True, default=None)

    class Meta:
        model = Invoice
        fields = ["number", "code", "date", "customer", "customer_code", "customer_name", "customer_phone", "total", "status",
                  "status_display", "paid_on"]


class EstimateItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = EstimateItem
        fields = ["id", "product_name", "quantity", "rate", "amount"]
        read_only_fields = ["id"]


class EstimateSerializer(serializers.ModelSerializer):
    items = EstimateItemSerializer(many=True, read_only=True)

    class Meta:
        model = Estimate
        fields = ["id", "code", "party_name", "date", "total", "items"]
        read_only_fields = ["id", "code", "total"]
