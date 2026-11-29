from .api_utils import OFFICE_ROLES, ROLE_ADMIN, user_role
from .models import CompanyProfile
from .modules import disabled_keys, is_master, page_rules


def app_context(request):
    role = user_role(getattr(request, "user", None))
    employee = getattr(request.user, "employee", None) if getattr(request, "user", None) and request.user.is_authenticated else None
    user = getattr(request, "user", None)
    master = is_master(user)
    off = disabled_keys(request) if user is not None and user.is_authenticated else set()
    return {
        "is_master": master,
        # links to turned-off modules: hidden for everyone, shown marked "Off" for the master
        "modules_off": {"hide": not master, "modules": page_rules(off)},
        "role": "Master" if master else role,
        "is_office": role in OFFICE_ROLES,
        "is_admin_role": role == ROLE_ADMIN,
        "current_employee": employee,
        "company": CompanyProfile.get() if request.path != "/healthz" else None,
    }
