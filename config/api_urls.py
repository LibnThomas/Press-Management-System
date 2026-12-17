"""REST API routes - every endpoint is a DRF APIView."""
from django.urls import path

from accounts import api as accounts
from accounts import profile_api
from billing import api as billing
from core import api as core
from core import master_api
from core import search as search_api
from core import system_api
from customers import api as customers
from orders import api as orders
from suppliers import api as suppliers

urlpatterns = [
    # authentication & employees
    path("auth/login/", accounts.LoginAPI.as_view(), name="api-login"),
    path("auth/logout/", accounts.LogoutAPI.as_view(), name="api-logout"),
    path("auth/me/", accounts.MeAPI.as_view(), name="api-me"),
    path("profile/", profile_api.ProfileAPI.as_view(), name="api-profile"),
    path("profile/password/", profile_api.ChangePasswordAPI.as_view(), name="api-profile-password"),
    # Global Search (top bar): pages and records from every module the login may open
    path("search/", search_api.SearchAPI.as_view(), name="api-search"),
    # master login only: module on / off switches
    path("master/modules/", master_api.ModulesAPI.as_view(), name="api-master-modules"),
    path("master/numbering/", master_api.NumberingAPI.as_view(), name="api-master-numbering"),
    path("master/backups/", system_api.BackupsAPI.as_view(), name="api-master-backups"),
    path("master/backups/restore/", system_api.BackupRestoreAPI.as_view(), name="api-master-backup-restore"),
    path("master/backups/upload/", system_api.BackupUploadAPI.as_view(), name="api-master-backup-upload"),
    path("master/backups/download/", system_api.BackupDownloadAPI.as_view(), name="api-master-backup-download"),
    path("master/backups/folders/", system_api.BackupFoldersAPI.as_view(), name="api-master-backup-folders"),
    path("master/theme/", system_api.ThemeAPI.as_view(), name="api-master-theme"),
    path("master/theme/preview/", system_api.ThemePreviewAPI.as_view(), name="api-master-theme-preview"),
    # subscription: Admin renews with a renewal code; the master login makes codes and can set the date
    path("subscription/", system_api.SubscriptionAPI.as_view(), name="api-subscription"),
    path("subscription/renew/", system_api.SubscriptionRenewAPI.as_view(), name="api-subscription-renew"),
    path("subscription/code/", system_api.SubscriptionCodeAPI.as_view(), name="api-subscription-code"),
    path("subscription/date/", system_api.SubscriptionDateAPI.as_view(), name="api-subscription-date"),
    path("employees/", accounts.EmployeeListAPI.as_view(), name="api-employees"),
    path("employees/next-id/", accounts.EmployeeNextIdAPI.as_view()),
    path("employees/<int:pk>/", accounts.EmployeeDetailAPI.as_view(), name="api-employee"),

    # dashboard, reports, settings, backup
    path("dashboard/", core.DashboardAPI.as_view(), name="api-dashboard"),
    path("reports/orders/<slug:report>/", core.OrderReportAPI.as_view(), name="api-report-orders"),
    path("reports/invoices/", core.InvoiceReportAPI.as_view(), name="api-report-invoices"),
    path("company/", core.CompanyProfileAPI.as_view(), name="api-company"),
    path("company/images/<slug:kind>/", core.CompanyImageAPI.as_view(), name="api-company-image"),

    # customers
    path("customers/", customers.CustomerListAPI.as_view(), name="api-customers"),
    path("customers/next-id/", customers.CustomerNextIdAPI.as_view()),
    path("customers/<int:pk>/", customers.CustomerDetailAPI.as_view(), name="api-customer"),

    # work orders, quotes, production, delivery
    path("orders/", orders.OrderListAPI.as_view(), name="api-orders"),
    path("orders/next-id/", orders.OrderNextIdAPI.as_view()),
    path("orders/tracker/", orders.OrderTrackerAPI.as_view(), name="api-order-tracker"),
    path("orders/lookups/", orders.OrderLookupsAPI.as_view()),
    path("orders/<int:pk>/", orders.OrderDetailAPI.as_view(), name="api-order"),
    path("orders/<int:pk>/progress/", orders.OrderProgressAPI.as_view()),
    path("orders/<int:pk>/admin-finish/", orders.OrderAdminFinishAPI.as_view()),
    path("production/<slug:section>/", orders.ProductionAPI.as_view(), name="api-production"),
    path("production/<slug:section>/take/", orders.ProductionTakeAPI.as_view()),
    path("production/<slug:section>/finish/", orders.ProductionFinishAPI.as_view()),
    path("deliveries/", orders.DeliveryListAPI.as_view(), name="api-deliveries"),
    path("deliveries/<int:pk>/", orders.DeliveryDetailAPI.as_view(), name="api-delivery"),

    # billing
    path("invoices/", billing.InvoiceListAPI.as_view(), name="api-invoices"),
    path("invoices/meta/", billing.InvoiceMetaAPI.as_view()),
    path("invoices/billable-orders/", billing.BillableOrdersAPI.as_view()),
    path("invoices/<int:number>/", billing.InvoiceDetailAPI.as_view(), name="api-invoice"),
    path("invoices/<int:number>/items/", billing.InvoiceItemsAPI.as_view()),
    path("invoices/<int:number>/items/<int:item_id>/", billing.InvoiceItemDetailAPI.as_view()),
    path("invoices/<int:number>/save/", billing.InvoiceSaveAPI.as_view()),
    path("invoices/<int:number>/pay/", billing.InvoicePayAPI.as_view()),
    path("estimates/", billing.EstimateListAPI.as_view(), name="api-estimates"),
    path("estimates/<int:pk>/", billing.EstimateDetailAPI.as_view()),
    path("estimates/<int:pk>/items/", billing.EstimateItemsAPI.as_view()),
    path("estimates/<int:pk>/items/<int:item_id>/", billing.EstimateItemDetailAPI.as_view()),

    # suppliers
    path("suppliers/summary/", suppliers.SupplierSummaryAPI.as_view()),
    path("suppliers/paper/", suppliers.PaperProductListAPI.as_view(), name="api-paper-products"),
    path("suppliers/paper/next-ids/", suppliers.PaperNextIdsAPI.as_view()),
    path("suppliers/paper/catalog/", suppliers.PaperCatalogAPI.as_view()),
    path("suppliers/paper/suppliers/", suppliers.PaperSupplierListAPI.as_view()),
    path("suppliers/paper/suppliers/<int:pk>/", suppliers.PaperSupplierDetailAPI.as_view()),
    path("suppliers/paper/<int:pk>/", suppliers.PaperProductDetailAPI.as_view()),
    path("suppliers/ink/", suppliers.InkListAPI.as_view(), name="api-ink"),
    path("suppliers/ink/next-id/", suppliers.InkNextIdAPI.as_view()),
    path("suppliers/ink/lookups/", suppliers.InkLookupsAPI.as_view()),
    path("suppliers/ink/<int:pk>/", suppliers.InkDetailAPI.as_view()),
    path("suppliers/printers/", suppliers.PrinterListAPI.as_view(), name="api-printers"),
    path("suppliers/printers/next-id/", suppliers.PrinterNextIdAPI.as_view()),
    path("suppliers/printers/lookups/", suppliers.PrinterLookupsAPI.as_view()),
    path("suppliers/printers/<int:pk>/", suppliers.PrinterDetailAPI.as_view()),
    path("suppliers/materials/", suppliers.MaterialListAPI.as_view(), name="api-materials"),
    path("suppliers/materials/next-id/", suppliers.MaterialNextIdAPI.as_view()),
    path("suppliers/materials/<int:pk>/", suppliers.MaterialDetailAPI.as_view()),
    path("suppliers/paper-prices/", suppliers.PaperPriceListAPI.as_view(), name="api-paper-prices"),
    path("suppliers/paper-prices/<int:pk>/", suppliers.PaperPriceDetailAPI.as_view()),
]
