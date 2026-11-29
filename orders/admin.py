from django.contrib import admin

from .models import Delivery, DeliveryEntry, Order, PrintSection, WorkLog


class PrintSectionInline(admin.StackedInline):
    model = PrintSection
    extra = 0


class WorkLogInline(admin.TabularInline):
    model = WorkLog
    extra = 0


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "is_quote", "customer_name", "job_title", "delivery_date", "status",
                    "dtp_status", "printing_status", "binding_status", "delivery_status", "payment_status")
    list_filter = ("kind", "is_quote", "status")
    search_fields = ("id", "customer_name", "job_title", "customer_phone")
    inlines = [PrintSectionInline, WorkLogInline]


admin.site.register(Delivery)
admin.site.register(DeliveryEntry)
