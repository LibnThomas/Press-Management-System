from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers

from .models import Employee

User = get_user_model()


class EmployeeSerializer(serializers.ModelSerializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = Employee
        fields = ["id", "code", "name", "address", "phone", "email", "department", "username", "password"]
        read_only_fields = ["id", "code"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["username"] = instance.user.username
        return data

    def validate_username(self, value):
        value = value.strip()
        qs = User.objects.filter(username__iexact=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.user_id)
        if qs.exists():
            raise serializers.ValidationError("This user name is already taken. Please choose another one.")
        return value

    def validate(self, attrs):
        if self.instance is None and not attrs.get("password"):
            raise serializers.ValidationError({"password": "Password is required for a new employee."})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        username = validated_data.pop("username")
        password = validated_data.pop("password")
        user = User.objects.create_user(username=username, password=password,
                                        email=validated_data.get("email", ""),
                                        first_name=validated_data.get("name", "")[:150])
        return Employee.objects.create(user=user, **validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        username = validated_data.pop("username", None)
        password = validated_data.pop("password", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        instance.save()
        user = instance.user
        if username:
            user.username = username
        if password:
            user.set_password(password)
        user.email = instance.email
        user.first_name = instance.name[:150]
        user.save()
        return instance
