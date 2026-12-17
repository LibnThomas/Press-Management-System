"""Shared helpers for the REST API: permissions, error format, small utilities."""
from decimal import Decimal, InvalidOperation

from django.db.models import Q
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

ROLE_ADMIN = "Admin"
ROLE_FRONT_OFFICE = "Front Office"
ROLE_DTP = "DTP"
ROLE_PRINTING = "Printing"
ROLE_BINDING = "Binding"
OFFICE_ROLES = {ROLE_ADMIN, ROLE_FRONT_OFFICE}


def user_role(user):
    """Department of the logged-in user (superusers count as Admin)."""
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser:
        return ROLE_ADMIN
    employee = getattr(user, "employee", None)
    return employee.department if employee else None


class IsOffice(permissions.BasePermission):
    """Admin and Front Office staff (the old 'Production Controller' screen)."""

    message = "Only Admin or Front Office staff can do this."

    def has_permission(self, request, view):
        return user_role(request.user) in OFFICE_ROLES


class IsAdminRole(permissions.BasePermission):
    message = "Only an Admin can do this."

    def has_permission(self, request, view):
        return user_role(request.user) == ROLE_ADMIN


def exception_handler(exc, context):
    """Return errors as {"detail": "...", "errors": {...}} so the UI can show them."""
    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    data = response.data
    if isinstance(data, dict) and "detail" not in data:
        first = None
        for key, value in data.items():
            msg = value[0] if isinstance(value, list) and value else value
            if isinstance(msg, dict):
                msg = next(iter(msg.values()), "")
                msg = msg[0] if isinstance(msg, list) and msg else msg
            first = f"{key.replace('_', ' ').capitalize()}: {msg}" if key != "non_field_errors" else str(msg)
            break
        response.data = {"detail": first or "Please check the form.", "errors": data}
    elif isinstance(data, list):
        response.data = {"detail": str(data[0]) if data else "Request failed."}
    return response


def error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"detail": message}, status=code)


def to_decimal(value, default=Decimal("0")):
    if value in (None, ""):
        return default
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return default


def search_filter(queryset, text, fields):
    """Case-insensitive 'contains' search over several fields (numeric-friendly).

    A record number field ("code", e.g. INV-0012) also matches a typed number: "12", "0012", "inv12".
    """
    from .numbering import number_query

    text = (text or "").strip()
    if not text:
        return queryset
    query = Q()
    for field in fields:
        query |= Q(**{f"{field}__icontains": text})
        if field == "code" or field.endswith("__code"):
            by_number = number_query(text, field)
            if by_number is not None:
                query |= by_number
    return queryset.filter(query)


def amount_in_words(number):
    """Indian-style number to words, e.g. 125000 -> 'ONE LAKH TWENTY FIVE THOUSAND'."""
    number = int(round(number))
    if number == 0:
        return "ZERO"
    if number < 0:
        return "MINUS " + amount_in_words(-number)
    units = [
        "ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN",
        "ELEVEN", "TWELVE", "THIRTEEN", "FOURTEEN", "FIFTEEN", "SIXTEEN", "SEVENTEEN",
        "EIGHTEEN", "NINETEEN",
    ]
    tens = ["ZERO", "TEN", "TWENTY", "THIRTY", "FORTY", "FIFTY", "SIXTY", "SEVENTY", "EIGHTY", "NINETY"]
    words = ""
    if number // 10000000:
        words += amount_in_words(number // 10000000) + " CRORE "
        number %= 10000000
    if number // 100000:
        words += amount_in_words(number // 100000) + " LAKH "
        number %= 100000
    if number // 1000:
        words += amount_in_words(number // 1000) + " THOUSAND "
        number %= 1000
    if number // 100:
        words += amount_in_words(number // 100) + " HUNDRED "
        number %= 100
    if number:
        if words:
            words += "AND "
        if number < 20:
            words += units[number]
        else:
            words += tens[number // 10]
            if number % 10:
                words += " " + units[number % 10]
    return " ".join(words.split())
