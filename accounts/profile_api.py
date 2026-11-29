"""My Profile: every login can see and edit its own details and change its own password."""
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api_utils import error, user_role
from core.modules import is_master

User = get_user_model()


def profile_data(user):
    employee = getattr(user, "employee", None)
    master = is_master(user)
    return {
        "username": user.username,
        "name": employee.name if employee else (user.get_full_name() or user.username),
        "role": "Master" if master else (user_role(user) or ""),
        "employee_id": employee.id if employee else None,
        "phone": employee.phone if employee else "",
        "email": employee.email if employee else user.email,
        "address": employee.address if employee else "",
        "is_employee": employee is not None,
        "is_master": master,
        "last_login": user.last_login,
        "date_joined": user.date_joined,
    }


class ProfileAPI(APIView):
    """GET my details; PUT {name, username, phone, email, address} to change them.
    Department and employee ID can only be changed by an Admin on the Employees page."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(profile_data(request.user))

    @transaction.atomic
    def put(self, request):
        user = request.user
        data = request.data
        name = (data.get("name") or "").strip()
        username = (data.get("username") or "").strip()
        email = (data.get("email") or "").strip()
        if not name:
            return error("Please enter your name.")
        if not username:
            return error("Please enter a user name.")
        if User.objects.filter(username__iexact=username).exclude(pk=user.pk).exists():
            return error("This user name is already taken. Please choose another one.")
        if email and ("@" not in email or "." not in email.split("@")[-1]):
            return error("Please enter a valid email address.")
        employee = getattr(user, "employee", None)
        if employee is not None:
            employee.name = name[:150]
            employee.phone = (data.get("phone") or "").strip()[:40]
            employee.email = email
            employee.address = (data.get("address") or "").strip()
            employee.save()
        user.username = username
        user.first_name = name[:150]
        user.email = email
        user.save()
        return Response(dict(profile_data(user), detail="Your profile has been saved."))


class ChangePasswordAPI(APIView):
    """POST {current_password, new_password, confirm_password}."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        current = request.data.get("current_password") or ""
        new = request.data.get("new_password") or ""
        confirm = request.data.get("confirm_password") or ""
        if not user.check_password(current):
            return error("Your current password is not correct.")
        if not new:
            return error("Please enter a new password.")
        if new != confirm:
            return error("The new password and the confirmation do not match.")
        if new == current:
            return error("The new password is the same as the current one.")
        try:
            validate_password(new, user)
        except ValidationError as exc:
            return error(" ".join(exc.messages))
        user.set_password(new)
        user.save()
        update_session_auth_hash(request, user)  # stay logged in on this device
        return Response({"detail": "Your password has been changed."})
