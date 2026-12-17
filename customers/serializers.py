from rest_framework import serializers

from .models import Customer


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = [
            "id", "code", "name", "address", "phone", "email", "gstin",
            "contact1_name", "contact1_phone", "contact2_name", "contact2_phone",
            "contact3_name", "contact3_phone", "contact4_name", "contact4_phone",
        ]
        read_only_fields = ["id", "code"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Customer name is required.")
        return value
