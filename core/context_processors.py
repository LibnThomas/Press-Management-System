from django.conf import settings

from .api_utils import OFFICE_ROLES, ROLE_ADMIN, user_role
from .models import CompanyProfile, SystemConfig, builtin_image
from .modules import disabled_keys, is_master, page_rules
from .subscription import browser_rules, request_state
from .themes import CUSTOM, brand_colours, custom_css
from .themes import clean as clean_theme


def share_image_url(request):
    """Full address of the link-preview picture (static/img/og-image.png).

    Behind Cloudflare the app itself is reached over http, but people open https; Cloudflare says
    so in X-Forwarded-Proto, so the address is written with https then. This only builds a link.
    """
    url = request.build_absolute_uri(builtin_image("og-image.png"))
    forwarded = request.META.get("HTTP_X_FORWARDED_PROTO", "").split(",")[0].strip().lower()
    if url.startswith("http://") and forwarded == "https":
        url = "https://" + url[len("http://"):]
    return url


def app_context(request):
    role = user_role(getattr(request, "user", None))
    employee = getattr(request.user, "employee", None) if getattr(request, "user", None) and request.user.is_authenticated else None
    user = getattr(request, "user", None)
    master = is_master(user)
    logged_in = user is not None and user.is_authenticated
    off = disabled_keys(request) if logged_in else set()
    subscription = None
    if logged_in and request.path != "/healthz":
        subscription = dict(request_state(request))
        subscription.update(browser_rules())
        # with the Subscription module turned off, only the master login can renew
        hidden = "subscription" in off and not master
        subscription["can_renew"] = role == ROLE_ADMIN and not hidden
        subscription["contact"] = ("Please contact your system provider to renew the subscription."
                                   if role == ROLE_ADMIN else "Please ask your administrator to renew the subscription.")
        subscription["is_master"] = master
        subscription["user"] = user.username
        subscription["install_id"] = SystemConfig.get().install_id
    config = SystemConfig.get() if request.path != "/healthz" else None
    # Global Search box in the top bar: "on", "off" (turned off, only the master still sees it) or None
    global_search = None
    if logged_in:
        global_search = "off" if "global_search" in disabled_keys(request) else "on"
        if global_search == "off" and not master:
            global_search = None
    theme = clean_theme(config.theme) if config else "purple"
    return {
        "csrf_cookie_name": settings.CSRF_COOKIE_NAME,  # read by app.js for the X-CSRFToken header
        "theme": theme,
        "brand": brand_colours(config) if config else None,  # error pages carry their own styles
        # the master's own colours: CSS made only from checked #rrggbb values
        "theme_css": custom_css({"sidebar": config.custom_sidebar, "primary": config.custom_primary,
                                 "accent": config.custom_accent}) if theme == CUSTOM else "",
        "subscription": subscription,
        "is_master": master,
        "global_search": global_search,
        # links to turned-off modules: hidden for everyone, shown marked "Off" for the master
        "modules_off": {"hide": not master, "modules": page_rules(off)},
        "role": "Master" if master else role,
        "is_office": role in OFFICE_ROLES,
        "is_admin_role": role == ROLE_ADMIN,
        "current_employee": employee,
        "company": CompanyProfile.get() if request.path != "/healthz" else None,
        "share_image": share_image_url(request) if request.path != "/healthz" else "",
    }
