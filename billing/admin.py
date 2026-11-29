from django.contrib import admin

from .models import Estimate, EstimateItem, Invoice, InvoiceItem


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 0


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("number", "date", "customer_name", "total", "status")
    list_filter = ("status",)
    search_fields = ("number", "customer_name", "customer_phone")
    inlines = [InvoiceItemInline]


class EstimateItemInline(admin.TabularInline):
    model = EstimateItem
    extra = 0


@admin.register(Estimate)
class EstimateAdmin(admin.ModelAdmin):
    list_display = ("id", "party_name", "date", "total")
    inlines = [EstimateItemInline]
