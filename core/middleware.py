"""Blocks modules the master login has turned off (see core/modules.py)."""
from django.http import JsonResponse
from django.shortcuts import render

from .modules import LABELS, disabled_keys, is_master, module_for

OFF_MESSAGE = "This module has been turned off. Please contact the administrator."


class ModuleGateMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not is_master(user):
            off = disabled_keys(request)
            if off:
                key = module_for(request.path, request.GET, request.method)
                if key in off:
                    if request.path.startswith("/api/"):
                        return JsonResponse({"detail": OFF_MESSAGE}, status=403)
                    return render(request, "module_off.html", {"module_label": LABELS[key]}, status=403)
        return self.get_response(request)
