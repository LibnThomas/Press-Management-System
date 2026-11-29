from django.contrib import admin

from .models import (InkSupplier, MaterialSupplier, PaperCatalog, PaperProduct, PaperSellingPrice,
                     PaperSupplier, PrintingProvider)


class PaperProductInline(admin.TabularInline):
    model = PaperProduct
    extra = 0


@admin.register(PaperSupplier)
class PaperSupplierAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "place", "phone")
    search_fields = ("name", "phone")
    inlines = [PaperProductInline]


admin.site.register(PaperCatalog)
admin.site.register(PaperProduct)
admin.site.register(InkSupplier)
admin.site.register(PrintingProvider)
admin.site.register(MaterialSupplier)
admin.site.register(PaperSellingPrice)
