from django.contrib import admin

from .models import CompanyProfile, Counter, ModuleSetting
from .modules import is_master


def master_only(request):
    """The /django-admin/ site can change anything, so only the master login may use it."""
    return request.user.is_active and request.user.is_staff and is_master(request.user)


admin.site.has_permission = master_only


@admin.register(ModuleSetting)
class ModuleSettingAdmin(admin.ModelAdmin):
    list_display = ("key", "enabled", "updated_at")


@admin.register(Counter)
class CounterAdmin(admin.ModelAdmin):
    list_display = ("name", "next_value")


@admin.register(CompanyProfile)
class CompanyProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "gstin", "phone")
