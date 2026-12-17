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


# ------------------------------------------------------------------ record numbers (Master → Numbering)
def _numbering_rows():
    from . import numbering

    rows = []
    for key in numbering.KEYS:
        fmt = numbering.get_format(key)
        top = numbering.highest(key)
        rows.append({
            "key": key, "label": numbering.LABELS[key], "prefix": fmt.prefix, "separator": fmt.separator,
            "digits": fmt.digits, "next_number": fmt.next_number, "next_code": numbering.peek(key),
            "highest": top, "default_prefix": numbering.DEFAULT_PREFIX[key],
        })
    return rows


class NumberingAPI(APIView):
    """GET how every kind of record is numbered / PUT {"series": [{key, prefix, separator, digits, next_number}]}.

    A change applies to records made afterwards; numbers already given out never change.
    """

    permission_classes = [IsMaster]

    def get(self, request):
        from . import numbering
        return Response({"series": _numbering_rows(), "separators": numbering.SEPARATORS,
                         "min_digits": numbering.MIN_DIGITS, "max_digits": numbering.MAX_DIGITS})

    def put(self, request):
        from django.db import transaction

        from . import numbering
        from .models import NumberFormat

        given = request.data.get("series")
        if not isinstance(given, list) or not given:
            return Response({"detail": "Nothing to save."}, status=400)
        wanted, problems = {}, []
        for row in given:
            key = str((row or {}).get("key", ""))
            if key not in numbering.KEYS:
                return Response({"detail": f"Unknown kind of record: {key}."}, status=400)
            label = numbering.LABELS[key]
            prefix = str(row.get("prefix", "")).strip().upper()
            separator = str(row.get("separator", ""))
            try:
                digits = int(row.get("digits"))
                next_number = int(row.get("next_number"))
            except (TypeError, ValueError):
                problems.append(f"{label}: enter the digits and the next number as whole numbers.")
                continue
            if not numbering.PREFIX_RE.match(prefix):
                problems.append(f"{label}: the prefix must start with a letter and have 1 to 8 letters or digits.")
            if separator not in numbering.SEPARATORS:
                problems.append(f"{label}: choose -, / or no separator.")
            if not numbering.MIN_DIGITS <= digits <= numbering.MAX_DIGITS:
                problems.append(f"{label}: digits must be {numbering.MIN_DIGITS} to {numbering.MAX_DIGITS}.")
            top = numbering.highest(key)
            if next_number <= top:
                problems.append(f"{label}: the next number must be more than {top}, the highest number already used.")
            if next_number > 99_999_999:
                problems.append(f"{label}: the next number is too large.")
            wanted[key] = {"prefix": prefix, "separator": separator, "digits": digits, "next_number": next_number}
        seen = {}
        for key, w in wanted.items():
            if w["prefix"] in seen:
                problems.append(f"{numbering.LABELS[key]} and {numbering.LABELS[seen[w['prefix']]]} have the same "
                                f"prefix {w['prefix']}; each kind of record needs its own.")
            seen[w["prefix"]] = key
        current = {f.key: f.prefix for f in NumberFormat.objects.all()}
        for key in numbering.KEYS:
            if key not in wanted:
                prefix = current.get(key, numbering.DEFAULT_PREFIX[key])
                if prefix in seen:
                    problems.append(f"{numbering.LABELS[seen[prefix]]}: the prefix {prefix} is already used for "
                                    f"{numbering.LABELS[key]}.")
        if problems:
            return Response({"detail": " ".join(problems[:4]), "problems": problems}, status=400)
        changed = []
        with transaction.atomic():
            for key, w in wanted.items():
                fmt = numbering.get_format(key, lock=True)
                if (fmt.prefix, fmt.separator, fmt.digits, fmt.next_number) != (
                        w["prefix"], w["separator"], w["digits"], w["next_number"]):
                    changed.append(numbering.LABELS[key])
                    fmt.prefix, fmt.separator, fmt.digits, fmt.next_number = (
                        w["prefix"], w["separator"], w["digits"], w["next_number"])
                    fmt.save()
        detail = ("Saved. New " + ", ".join(changed).lower() + " get the new numbers; existing numbers stay as they are."
                  if changed else "Nothing was changed.")
        return Response({"detail": detail, "series": _numbering_rows()})
