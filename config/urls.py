from django.contrib import admin
from django.urls import include, path

from core import offline
from core import views as v

ADMIN = {"Admin"}

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("config.api_urls")),

    path("login/", v.LoginPage.as_view(), name="login"),
    # the app's own page when it can't be reached (instead of the browser's or Cloudflare's), see core/offline.py
    path("sw.js", offline.service_worker, name="service-worker"),
    path("offline/", offline.offline_page, name="offline"),
    path("healthz", offline.healthz, name="healthz"),
    path("", v.page("dashboard.html"), name="dashboard"),

    # customers
    path("customers/", v.page("customers/list.html"), name="customers"),
    path("customers/new/", v.page("customers/form.html"), name="customer-new"),
    path("customers/<int:pk>/", v.page("customers/form.html"), name="customer-edit"),

    # work orders & quotes
    path("orders/new/", v.page("orders/form.html"), name="order-new"),
    path("orders/<int:pk>/", v.page("orders/form.html"), name="order-edit"),
    path("orders/monitor/", v.page("orders/monitor.html"), name="order-monitor"),
    path("orders/list/", v.page("orders/list.html"), name="order-list"),
    path("orders/tracker/", v.page("orders/tracker.html"), name="order-tracker"),
    path("orders/copy/", v.page("orders/copy.html"), name="order-copy"),
    path("orders/delete/", v.page("orders/delete.html"), name="order-delete"),
    path("quotes/", v.page("orders/quotes.html"), name="quotes"),

    # production sections
    path("production/<slug:section>/", v.ProductionPage.as_view(), name="production"),
    path("delivery/", v.page("delivery.html"), name="delivery"),

    # billing
    path("billing/new/", v.page("billing/invoice_form.html"), name="invoice-new"),
    path("billing/<int:number>/", v.page("billing/invoice_form.html"), name="invoice-edit"),
    path("billing/invoices/", v.page("billing/invoices.html"), name="invoices"),
    path("billing/payments/", v.page("billing/payments.html"), name="payments"),
    path("billing/estimate/", v.page("billing/estimate.html"), name="estimate"),
    path("calculator/", v.page("calculator.html"), name="calculator"),

    # suppliers
    path("suppliers/", v.page("suppliers/summary.html"), name="suppliers"),
    path("suppliers/paper/", v.page("suppliers/paper_list.html"), name="paper-suppliers"),
    path("suppliers/paper/new/", v.page("suppliers/paper_form.html"), name="paper-new"),
    path("suppliers/paper/<int:pk>/", v.page("suppliers/paper_form.html"), name="paper-edit"),
    path("suppliers/ink/", v.page("suppliers/ink_list.html"), name="ink-suppliers"),
    path("suppliers/ink/new/", v.page("suppliers/ink_form.html"), name="ink-new"),
    path("suppliers/ink/<int:pk>/", v.page("suppliers/ink_form.html"), name="ink-edit"),
    path("suppliers/printers/", v.page("suppliers/printer_list.html"), name="printers"),
    path("suppliers/printers/new/", v.page("suppliers/printer_form.html"), name="printer-new"),
    path("suppliers/printers/<int:pk>/", v.page("suppliers/printer_form.html"), name="printer-edit"),
    path("suppliers/materials/", v.page("suppliers/material_list.html"), name="materials"),
    path("suppliers/materials/new/", v.page("suppliers/material_form.html"), name="material-new"),
    path("suppliers/materials/<int:pk>/", v.page("suppliers/material_form.html"), name="material-edit"),
    path("suppliers/paper-prices/", v.page("suppliers/paper_prices.html"), name="paper-prices"),

    # employees (admin only)
    path("employees/", v.page("employees/list.html", roles=ADMIN), name="employees"),
    path("employees/new/", v.page("employees/form.html", roles=ADMIN), name="employee-new"),
    path("employees/<int:pk>/", v.page("employees/form.html", roles=ADMIN), name="employee-edit"),

    # reports & printing
    path("reports/", v.page("reports/index.html"), name="reports"),
    path("reports/orders/<slug:report>/", v.ReportPage.as_view(), name="report-orders"),
    path("reports/invoices/", v.page("reports/invoices.html"), name="report-invoices"),
    path("print/work-order/<int:pk>/", v.WorkOrderPrint.as_view(), name="print-work-order"),
    path("print/invoice/<int:number>/", v.InvoicePrint.as_view(), name="print-invoice"),
    path("print/estimate/<int:pk>/", v.EstimatePrint.as_view(), name="print-estimate"),

    # Global Search: every result for what was typed (Enter in the top-bar search box)
    path("search/", v.page("search.html", roles=None), name="search"),

    # settings & about
    path("settings/", v.page("settings.html", roles=ADMIN), name="settings"),
    path("about/", v.page("about.html", roles=None), name="about"),
    path("profile/", v.page("profile/profile.html", roles=None), name="profile"),
    path("profile/password/", v.page("profile/password.html", roles=None), name="profile-password"),
    path("subscription/", v.page("subscription.html", roles=ADMIN), name="subscription"),
    path("master/modules/", v.MasterPage.as_view(template_name="master/modules.html"), name="master-modules"),
    path("master/backups/", v.MasterPage.as_view(template_name="master/backups.html"), name="master-backups"),
    path("master/theme/", v.MasterPage.as_view(template_name="master/theme.html"), name="master-theme"),
    path("master/numbering/", v.MasterPage.as_view(template_name="master/numbering.html"), name="master-numbering"),
    path("company/logo/", v.company_image, {"kind": "logo"}, name="company-logo"),
    path("company/icon/", v.company_image, {"kind": "icon"}, name="company-icon"),
]
