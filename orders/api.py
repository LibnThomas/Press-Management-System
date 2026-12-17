from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api_utils import OFFICE_ROLES, IsOffice, error, search_filter, user_role
from core import numbering
from customers.models import Customer
from suppliers.models import PaperCatalog, PaperSupplier, PrintingProvider

from .models import (FINISHED, INKS, OPERATIONS, PARTIAL, PENDING, PLATES, STARTED, WORK_TURN, Delivery,
                     DeliveryEntry, Order, PrintSection, WorkLog)
from .serializers import (DeliverySerializer, OrderRowSerializer, OrderSerializer, WorkLogSerializer)

ORDER_SEARCH_FIELDS = ["code", "quote_code", "customer__code", "customer_name", "customer_phone", "job_title"]

# Lists used by the Production Monitor, reports and other screens.
ORDER_VIEWS = {
    "in_production": ("In Production", Q(status__in=[PENDING, "processing"])),
    "completed_undelivered": ("Completed Undelivered",
                              Q(binding_status=FINISHED, delivery_status__in=[PENDING, PARTIAL])),
    "delivered_not_billed": ("Delivered Not Billed", Q(delivery_status=FINISHED, payment_status=PENDING)),
    "unattended": ("Un Attended", Q(status=PENDING)),
    "pending_works": ("Pending Works", Q(status="processing")),
    "finished": ("WOS 100% (Finished)", Q(status__in=[FINISHED])),
    "open": ("Open Orders", ~Q(status=FINISHED)),
    "all": ("All Work Orders", Q()),
}


def order_queryset(view_name="all", quotes=False):
    qs = Order.objects.filter(is_quote=quotes)
    if not quotes:
        qs = qs.filter(ORDER_VIEWS.get(view_name, ORDER_VIEWS["all"])[1])
    return qs.select_related("customer")


# ------------------------------------------------------------------ Order Tracker
TRACKER_STATUS = {
    "active": Q(status__in=[PENDING, "processing"]),  # what the dashboard counts as active works
    "pending": Q(status=PENDING),
    "processing": Q(status="processing"),
    "finished": Q(status=FINISHED),
    "admin": Q(status="admin"),
}
TRACKER_SORT = {
    "delivery": ("delivery_date", "id"),
    "-delivery": ("-delivery_date", "-id"),
    "newest": ("-id",),
    "oldest": ("id",),
}
TRACKER_LIMIT = 500


def _iso_date(value):
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def tracker_queryset(params, today=None):
    """Work orders matching the Order Tracker filters (every filter is optional):

    q         order no. (WO-0031 or 31), customer no., name, phone or job title
    status    active | pending | processing | finished | admin
    due       overdue | today | tomorrow | week   (by delivery date, counted from today)
    date      delivery (default) | order, with from / to = YYYY-MM-DD
    dtp, printing, binding   pending | started | finished
    delivery  pending | partial | finished
    billing   unbilled | billed | paid
    kind      standard | magazine
    """
    today = today or timezone.localdate()
    qs = Order.objects.filter(is_quote=False)
    status = params.get("status", "")
    if status in TRACKER_STATUS:
        qs = qs.filter(TRACKER_STATUS[status])
    field = "order_date" if params.get("date") == "order" else "delivery_date"
    due = params.get("due", "")
    start = end = None
    if due == "overdue":
        end = today - timedelta(days=1)
    elif due == "today":
        start = end = today
    elif due == "tomorrow":
        start = end = today + timedelta(days=1)
    elif due == "week":
        start, end = today, today + timedelta(days=6)
    else:
        start, end = _iso_date(params.get("from")), _iso_date(params.get("to"))
    if due in ("overdue", "today", "tomorrow", "week"):
        field = "delivery_date"
    if start:
        qs = qs.filter(**{f"{field}__gte": start})
    if end:
        qs = qs.filter(**{f"{field}__lte": end})
    for stage in ("dtp", "printing", "binding"):
        if params.get(stage) in (PENDING, STARTED, FINISHED):
            qs = qs.filter(**{f"{stage}_status": params.get(stage)})
    if params.get("delivery") in (PENDING, PARTIAL, FINISHED):
        qs = qs.filter(delivery_status=params.get("delivery"))
    billing = params.get("billing")
    if billing == "unbilled":
        qs = qs.filter(payment_status=PENDING, invoice_item__isnull=True)
    elif billing == "billed":
        qs = qs.filter(payment_status=PENDING, invoice_item__isnull=False)
    elif billing == "paid":
        qs = qs.filter(payment_status=FINISHED)
    if params.get("kind") in (Order.KIND_STANDARD, Order.KIND_MAGAZINE):
        qs = qs.filter(kind=params.get("kind"))
    return search_filter(qs, params.get("q"), ORDER_SEARCH_FIELDS)


class OrderTrackerAPI(APIView):
    """GET work orders for the Order Tracker page (filters: see tracker_queryset; sort = newest | oldest |
    delivery | -delivery). Returns the first 500 and the total."""

    permission_classes = [IsOffice]

    def get(self, request):
        today = timezone.localdate()
        qs = tracker_queryset(request.query_params, today)
        total = qs.count()
        order = TRACKER_SORT.get(request.query_params.get("sort"), TRACKER_SORT["newest"])
        rows = list(qs.select_related("customer", "invoice_item__invoice").order_by(*order)[:TRACKER_LIMIT])
        data = OrderRowSerializer(rows, many=True).data
        for row, order_obj in zip(data, rows):
            item = getattr(order_obj, "invoice_item", None)
            row["invoice"] = item.invoice_id if item else None
            row["invoice_code"] = item.invoice.code if item else None
            row["overdue"] = bool(order_obj.delivery_date and order_obj.delivery_date < today
                                  and order_obj.status in (PENDING, "processing"))
        return Response({"total": total, "shown": len(rows), "today": today, "results": data})


class OrderListAPI(APIView):
    """GET ?view=<name>&search=&kind= (or ?quotes=1) / POST create an order or a quote."""

    permission_classes = [IsOffice]

    def get(self, request):
        quotes = request.query_params.get("quotes") in ("1", "true")
        view_name = request.query_params.get("view", "all")
        qs = order_queryset(view_name, quotes)
        kind = request.query_params.get("kind")
        if kind:
            qs = qs.filter(kind=kind)
        qs = search_filter(qs, request.query_params.get("search"), ORDER_SEARCH_FIELDS)
        title = "Quotes" if quotes else ORDER_VIEWS.get(view_name, ORDER_VIEWS["all"])[0]
        return Response({"title": title, "results": OrderRowSerializer(qs, many=True).data})

    def post(self, request):
        serializer = OrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = serializer.save()
        return Response(OrderSerializer(order).data, status=201)


class OrderNextIdAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request):
        return Response({"next_code": numbering.peek("order"), "next_quote_code": numbering.peek("quote"),
                         "today": timezone.localdate()})


class OrderLookupsAPI(APIView):
    """Everything the work order forms need for their dropdowns."""

    permission_classes = [IsOffice]

    def get(self, request):
        def distinct(model, field):
            return list(model.objects.exclude(**{field: ""}).order_by(field)
                        .values_list(field, flat=True).distinct())

        return Response({
            "customers": list(Customer.objects.values("id", "code", "name", "phone", "address", "email", "gstin")),
            "paper_families": distinct(PaperCatalog, "family"),
            "papers": distinct(PaperCatalog, "paper"),
            "catalog": list(PaperCatalog.objects.values("family", "paper")),
            "suppliers": distinct(PaperSupplier, "name"),
            "printing_presses": distinct(PrintingProvider, "name"),
            "press_formats": distinct(PrintSection, "press_format"),
            "finish_formats": distinct(Order, "finish_format"),
            "inks": INKS,
            "plates": PLATES,
            "work_turn": WORK_TURN,
            "operations": OPERATIONS,
        })


class OrderDetailAPI(APIView):
    permission_classes = [IsOffice]

    def get_object(self, pk):
        return Order.objects.filter(pk=pk).prefetch_related("sections").first()

    def get(self, request, pk):
        order = self.get_object(pk)
        if not order:
            return error("Order not found.", 404)
        return Response(OrderSerializer(order).data)

    def put(self, request, pk):
        order = self.get_object(pk)
        if not order:
            return error("Order not found.", 404)
        serializer = OrderSerializer(order, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(OrderSerializer(order).data)

    @transaction.atomic
    def delete(self, request, pk):
        """Delete the order with its production logs, delivery and bill line (old Delete Order)."""
        order = self.get_object(pk)
        if not order:
            return error("Order not found.", 404)
        item = getattr(order, "invoice_item", None)
        invoice = item.invoice if item else None
        if invoice is not None and invoice.status == "paid":
            return error("This order is on a paid invoice and cannot be deleted.")
        if item:
            item.delete()
            invoice.recalculate()
        order.delete()
        return Response({"detail": "The order has been deleted successfully."})


class OrderProgressAPI(APIView):
    """Stage-by-stage status of one order (old Work Order Monitor side panel)."""

    permission_classes = [IsOffice]

    def get(self, request, pk):
        order = Order.objects.filter(pk=pk).first()
        if not order:
            return error("Order not found.", 404)
        logs = {log.section: WorkLogSerializer(log).data for log in order.work_logs.all()}
        delivery = getattr(order, "delivery", None)
        item = getattr(order, "invoice_item", None)
        bill = None
        if item:
            bill = {"number": item.invoice.number, "code": item.invoice.code, "date": item.invoice.date,
                    "status": item.invoice.get_status_display()}
        return Response({
            "order": OrderRowSerializer(order).data,
            "dtp": logs.get("dtp"),
            "printing": logs.get("printing"),
            "binding": logs.get("binding"),
            "delivery": DeliverySerializer(delivery).data if delivery else None,
            "bill": bill,
            "finished_by_admin": order.status == "admin",
        })


class OrderAdminFinishAPI(APIView):
    """Mark DTP, printing and binding as finished in one go (old 'Finish This Work')."""

    permission_classes = [IsOffice]

    def post(self, request, pk):
        order = Order.objects.filter(pk=pk, is_quote=False).first()
        if not order:
            return error("Order not found.", 404)
        if order.status == FINISHED:
            return error("This order is already finished.")
        order.dtp_status = order.printing_status = order.binding_status = FINISHED
        order.status = "admin"
        order.save()
        order.check_completed()
        return Response({"detail": f"Order {order.code} has been finished by admin.",
                         "order": OrderRowSerializer(order).data})


# -------------------------------------------------------------- production ---
SECTION_RULES = {
    # section: (role, queryset filter of jobs waiting for this section, status field)
    "dtp": ("DTP", Q(status=PENDING, dtp_status=PENDING), "dtp_status"),
    "printing": ("Printing", Q(dtp_status=FINISHED, printing_status=PENDING), "printing_status"),
    "binding": ("Binding", Q(printing_status=FINISHED, binding_status=PENDING), "binding_status"),
}


class ProductionMixin:
    def check_section(self, request, section):
        if section not in SECTION_RULES:
            return error("Unknown section.", 404)
        role = user_role(request.user)
        if role != SECTION_RULES[section][0] and role not in OFFICE_ROLES:
            return error("You do not have access to this section.", 403)
        return None


class ProductionAPI(ProductionMixin, APIView):
    """GET jobs waiting for the section plus the current employee's started/finished jobs."""

    def get(self, request, section):
        denied = self.check_section(request, section)
        if denied:
            return denied
        waiting = Order.objects.filter(is_quote=False).filter(SECTION_RULES[section][1]).order_by("delivery_date", "id")
        employee = getattr(request.user, "employee", None)
        logs = WorkLog.objects.filter(section=section).select_related("order")
        if employee:
            logs = logs.filter(employee=employee)
        else:
            logs = logs.filter(employee__isnull=True, employee_name=request.user.username)
        started = list(logs.filter(status=STARTED))
        finished = list(logs.filter(status=FINISHED)[:100])
        details = {}
        for o in list(waiting) + [log.order for log in started + finished]:
            details[o.id] = {"id": o.id, "code": o.code, "customer_name": o.customer_name, "customer_phone": o.customer_phone,
                             "job_title": o.job_title, "copies": o.copies, "delivery_date": o.delivery_date,
                             "description": o.description}
        return Response({
            "waiting": [{"id": o.id, "code": o.code, "job_title": o.job_title, "copies": o.copies,
                         "delivery_date": o.delivery_date, "customer_name": o.customer_name} for o in waiting],
            "started": WorkLogSerializer(started, many=True).data,
            "finished": WorkLogSerializer(finished, many=True).data,
            "orders": details,
        })


class ProductionTakeAPI(ProductionMixin, APIView):
    """POST {order_id}: allot the job to the logged-in employee."""

    @transaction.atomic
    def post(self, request, section):
        denied = self.check_section(request, section)
        if denied:
            return denied
        order = (Order.objects.select_for_update().filter(is_quote=False, pk=request.data.get("order_id"))
                 .filter(SECTION_RULES[section][1]).first())
        if not order:
            return error("This job is no longer available. Please refresh the list.")
        employee = getattr(request.user, "employee", None)
        WorkLog.objects.update_or_create(
            order=order, section=section,
            defaults={"employee": employee, "employee_name": employee.name if employee else request.user.username,
                      "status": STARTED, "started_at": timezone.now(), "finished_at": None})
        setattr(order, SECTION_RULES[section][2], STARTED)
        if section == "dtp":
            order.status = "processing"
        order.save()
        return Response({"detail": "The work has been successfully allotted to you."})


class ProductionFinishAPI(ProductionMixin, APIView):
    """POST {order_id}: mark the employee's started job as finished."""

    @transaction.atomic
    def post(self, request, section):
        denied = self.check_section(request, section)
        if denied:
            return denied
        log = WorkLog.objects.select_related("order").filter(
            section=section, order_id=request.data.get("order_id"), status=STARTED).first()
        if not log:
            return error("This job is not in your started list.")
        employee = getattr(request.user, "employee", None)
        if employee and log.employee_id and log.employee_id != employee.id and user_role(request.user) not in OFFICE_ROLES:
            return error("This job was taken by another employee.", 403)
        log.status = FINISHED
        log.finished_at = timezone.now()
        log.save()
        order = log.order
        setattr(order, SECTION_RULES[section][2], FINISHED)
        if order.status == PENDING:
            order.status = "processing"
        order.save()
        order.check_completed()
        return Response({"detail": "The job has been marked as finished."})


# ---------------------------------------------------------------- delivery ---
def deliverable_orders():
    return Order.objects.filter(is_quote=False, binding_status__in=[STARTED, FINISHED],
                                delivery_status__in=[PENDING, PARTIAL])


class DeliveryListAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request):
        qs = search_filter(deliverable_orders(), request.query_params.get("search"), ORDER_SEARCH_FIELDS)
        return Response(OrderRowSerializer(qs.order_by("delivery_date", "id"), many=True).data)


class DeliveryDetailAPI(APIView):
    """GET delivery status of an order / POST {copies} to record copies handed over now."""

    permission_classes = [IsOffice]

    def get(self, request, pk):
        order = Order.objects.filter(pk=pk, is_quote=False).first()
        if not order:
            return error("Order not found.", 404)
        delivery = getattr(order, "delivery", None)
        data = DeliverySerializer(delivery).data if delivery else {
            "total_copies": order.copies, "delivered_copies": 0, "balance_copies": order.copies,
            "last_delivered_on": None, "status": PENDING, "status_display": "Pending", "entries": []}
        return Response({"order": OrderRowSerializer(order).data, "delivery": data})

    @transaction.atomic
    def post(self, request, pk):
        order = Order.objects.select_for_update().filter(pk=pk, is_quote=False).first()
        if not order:
            return error("Order not found.", 404)
        if order.delivery_status == FINISHED:
            return error("This order has already been fully delivered.")
        try:
            copies = int(request.data.get("copies") or 0)
        except (TypeError, ValueError):
            return error("Enter the number of copies delivered now.")
        if copies <= 0:
            return error("Enter the number of copies delivered now.")
        delivery, _ = Delivery.objects.get_or_create(
            order=order, defaults={"total_copies": order.copies, "balance_copies": order.copies})
        delivery.total_copies = order.copies
        balance = order.copies - delivery.delivered_copies
        if copies > balance:
            return error(f"Only {balance} copies are left to deliver.")
        delivery.delivered_copies += copies
        delivery.balance_copies = order.copies - delivery.delivered_copies
        delivery.last_delivered_on = timezone.localdate()
        delivery.status = FINISHED if delivery.balance_copies == 0 else PARTIAL
        delivery.save()
        DeliveryEntry.objects.create(delivery=delivery, copies=copies, recorded_by=request.user)
        order.delivery_status = delivery.status
        order.save(update_fields=["delivery_status", "updated_at"])
        order.check_completed()
        message = ("Order delivery has been completed successfully." if delivery.status == FINISHED
                   else f"Delivery recorded. {delivery.balance_copies} copies still to deliver.")
        return Response({"detail": message, "delivery": DeliverySerializer(delivery).data})
