from django.contrib import admin

from .models import Employee, MasterAccount


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "department", "phone", "email")
    list_filter = ("department",)
    search_fields = ("name", "phone", "email")


@admin.register(MasterAccount)
class MasterAccountAdmin(admin.ModelAdmin):
    list_display = ("user", "created_at")
