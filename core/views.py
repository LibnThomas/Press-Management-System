"""HTML pages. Interactive screens are thin templates whose JavaScript talks to the
REST API (see */api.py); print layouts are rendered on the server."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.generic import TemplateView

from billing.models import Estimate, Invoice
from orders.models import Order

from .api_utils import OFFICE_ROLES, ROLE_ADMIN, user_role
from .modules import is_master
from .api import REPORT_TITLES, REPORTS


class PageView(LoginRequiredMixin, TemplateView):
    """Logged-in page restricted to some departments (None = any logged-in user)."""

    roles = OFFICE_ROLES
    extra = None

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and self.roles is not None and user_role(request.user) not in self.roles:
            employee = getattr(request.user, "employee", None)
            if employee and employee.home_url != request.path:
                return redirect(employee.home_url)
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(self.extra or {})
        ctx["today"] = timezone.localdate()
        return ctx


def page(template, roles=OFFICE_ROLES, **extra):
    return PageView.as_view(template_name=template, roles=roles, extra=extra)


def company_image(request, kind):
    """The uploaded company logo / browser tab icon, or the built-in picture when none is uploaded."""
    from .models import CompanyProfile, builtin_image

    company = CompanyProfile.objects.first()
    data, content_type = None, ""
    if company is not None:
        if kind == "icon" and company.icon_type:
            data, content_type = company.icon, company.icon_type
        elif company.logo_type:  # the logo doubles as the tab icon when no icon is uploaded
            data, content_type = company.logo, company.logo_type
    if not data:
        return redirect(builtin_image("favicon.png" if kind == "icon" else "logo.png"))
    response = HttpResponse(bytes(data), content_type=content_type)
    # the address carries ?v=<time of the last change>, so browsers may keep it until it changes
    response["Cache-Control"] = "public, max-age=31536000, immutable" if request.GET.get("v") else "no-cache"
    return response


class MasterPage(LoginRequiredMixin, TemplateView):
    """Pages only the master login can open."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not is_master(request.user):
            raise Http404  # other logins don't even learn the page exists
        return super().dispatch(request, *args, **kwargs)


class LoginPage(TemplateView):
    template_name = "login.html"

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            employee = getattr(request.user, "employee", None)
            return redirect(employee.home_url if employee else "/")
        return super().get(request, *args, **kwargs)


class ProductionPage(PageView):
    template_name = "production/section.html"
    roles = None

    SECTIONS = {"dtp": ("DTP", "DTP Section"), "printing": ("Printing", "Printing Section"),
                "binding": ("Binding", "Binding Section")}

    def dispatch(self, request, *args, **kwargs):
        section = kwargs.get("section")
        if section not in self.SECTIONS:
            raise Http404
        role = user_role(request.user) if request.user.is_authenticated else None
        if request.user.is_authenticated and role != self.SECTIONS[section][0] and role not in OFFICE_ROLES:
            employee = getattr(request.user, "employee", None)
            if employee:
                return redirect(employee.home_url)
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["section"] = kwargs["section"]
        ctx["section_title"] = self.SECTIONS[kwargs["section"]][1]
        return ctx


class ReportPage(PageView):
    template_name = "reports/orders_print.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        report = kwargs["report"]
        if report not in REPORTS:
            raise Http404
        ctx["report"] = report
        ctx["report_title"] = REPORT_TITLES[report]
        return ctx


class WorkOrderPrint(PageView):
    template_name = "print/work_order.html"
    roles = None  # production staff need the job sheet too

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        order = get_object_or_404(Order.objects.prefetch_related("sections"), pk=kwargs["pk"])
        ctx["order"] = order
        ctx["sections"] = list(order.sections.all())
        return ctx


INVOICE_COPIES = [("original", "Original for the Recipient"), ("duplicate", "Duplicate for the Supplier"),
                  ("triplicate", "Triplicate for the Transporter")]


class InvoicePrint(PageView):
    template_name = "print/invoice.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        invoice = get_object_or_404(Invoice, pk=kwargs["number"])
        items = list(invoice.items.all())
        ctx["invoice"] = invoice
        ctx["items"] = items
        # which copy this print is (?copy=original|duplicate|triplicate): its box is ticked
        copy = self.request.GET.get("copy", "")
        ctx["copy"] = copy if copy in dict(INVOICE_COPIES) else ""
        ctx["copy_label"] = dict(INVOICE_COPIES).get(ctx["copy"], "")  # shown on every page of a long bill
        ctx["copy_types"] = INVOICE_COPIES
        ctx["filler_rows"] = range(max(0, 12 - len(items)))  # only if the page script cannot lay out the pages
        return ctx


class EstimatePrint(PageView):
    template_name = "print/estimate.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["estimate"] = get_object_or_404(Estimate, pk=kwargs["pk"])
        return ctx


ADMIN_ONLY = {ROLE_ADMIN}
