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


class SubscriptionGateMiddleware:
    """After the cool-off period, block adding / changing things until the subscription is renewed.

    Reports, printing, read-only lists, the dashboard and the renewal page keep working.
    The master login is never blocked.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .subscription import LOCK_MESSAGE, blocked, request_state

        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not is_master(user):
            info = request_state(request)
            if info["status"] == "locked" and blocked(request.path, request.GET, request.method):
                if request.path.startswith("/api/"):
                    return JsonResponse({"detail": LOCK_MESSAGE, "code": "subscription_locked"}, status=403)
                return render(request, "subscription_locked.html", status=403)
        return self.get_response(request)


class ScheduledBackupMiddleware:
    """Makes the monthly / yearly database backup when it is due (checked in the background)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not request.path.startswith("/static/"):
            from .backups import maybe_run_scheduled
            maybe_run_scheduled()
        return response
