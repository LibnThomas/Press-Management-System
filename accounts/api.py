from django.contrib.auth import authenticate, login, logout
from django.views.decorators.csrf import ensure_csrf_cookie
from django.utils.decorators import method_decorator
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api_utils import IsAdminRole, error, search_filter, user_role
from core.models import Counter

from .models import Employee
from .serializers import EmployeeSerializer


def _me(user):
    employee = getattr(user, "employee", None)
    role = user_role(user)
    home = employee.home_url if employee else "/"
    return {
        "username": user.username,
        "name": employee.name if employee else (user.get_full_name() or user.username),
        "employee_id": employee.id if employee else None,
        "role": role,
        "home_url": home,
    }


@method_decorator(ensure_csrf_cookie, name="dispatch")
class LoginAPI(APIView):
    """POST {username, password} - starts a session. Redirect target depends on department."""

    permission_classes = [AllowAny]

    def post(self, request):
        username = (request.data.get("username") or "").strip()
        password = request.data.get("password") or ""
        if not username or not password:
            return error("Please enter your user name and password.")
        user = authenticate(request, username=username, password=password)
        if user is None:
            return error("Invalid user name or password.", 401)
        if not user.is_superuser and not hasattr(user, "employee"):
            return error("YOU HAVE NO ACCESS TO ANY SESSION, please contact the administrator.", 403)
        login(request, user)
        return Response(_me(user))


class LogoutAPI(APIView):
    def post(self, request):
        logout(request)
        return Response({"detail": "Logged out."})


class MeAPI(APIView):
    def get(self, request):
        return Response(_me(request.user))


class EmployeeListAPI(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        qs = Employee.objects.select_related("user")
        qs = search_filter(qs, request.query_params.get("search"),
                           ["name", "phone", "email", "department", "user__username"])
        return Response(EmployeeSerializer(qs, many=True).data)

    def post(self, request):
        serializer = EmployeeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        employee = serializer.save()
        return Response(EmployeeSerializer(employee).data, status=201)


class EmployeeNextIdAPI(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response({"next_id": Counter.peek("employee", Employee)})


class EmployeeDetailAPI(APIView):
    permission_classes = [IsAdminRole]

    def get_object(self, pk):
        return Employee.objects.select_related("user").filter(pk=pk).first()

    def get(self, request, pk):
        employee = self.get_object(pk)
        if not employee:
            return error("Employee not found.", 404)
        return Response(EmployeeSerializer(employee).data)

    def put(self, request, pk):
        employee = self.get_object(pk)
        if not employee:
            return error("Employee not found.", 404)
        serializer = EmployeeSerializer(employee, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, pk):
        employee = self.get_object(pk)
        if not employee:
            return error("Employee not found.", 404)
        if employee.user_id == request.user.id:
            return error("You cannot delete your own login.")
        employee.user.delete()  # cascades to the employee record
        return Response({"detail": "The employee has been deleted."})
