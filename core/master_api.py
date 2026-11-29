"""Module on / off switches - only for the master login."""
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .api_utils import error
from .models import ModuleSetting
from .modules import KEYS, LABELS, MODULES, is_master


class IsMaster(permissions.BasePermission):
    message = "Only the master login can do this."

    def has_permission(self, request, view):
        return is_master(request.user)


def _modules():
    off = set(ModuleSetting.objects.filter(enabled=False).values_list("key", flat=True))
    return [{"key": key, "label": label, "group": group, "enabled": key not in off}
            for key, label, group, _pages, _apis in MODULES]


class ModulesAPI(APIView):
    """GET the list of modules; POST {"key": ..., "enabled": true/false} to switch one."""

    permission_classes = [IsMaster]

    def get(self, request):
        return Response(_modules())

    def post(self, request):
        key = request.data.get("key")
        if key not in KEYS:
            return error("Unknown module.")
        enabled = request.data.get("enabled")
        if not isinstance(enabled, bool):
            return error("Say whether the module should be on or off.")
        ModuleSetting.objects.update_or_create(key=key, defaults={"enabled": enabled})
        state = "turned on" if enabled else "turned off"
        return Response({"detail": f"{LABELS[key]} has been {state}.", "modules": _modules()})
