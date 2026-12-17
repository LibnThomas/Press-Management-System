from datetime import date

from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from core import numbering
from core.api_utils import IsOffice, error, search_filter, to_decimal
from customers.models import Customer
from orders.models import FINISHED, PENDING, Order

from .models import Estimate, EstimateItem, InstantCounter, Invoice, InvoiceItem
from .serializers import EstimateSerializer, InvoiceRowSerializer, InvoiceSerializer


def _parse_date(value):
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _apply_customer(invoice, data):
    customer = Customer.objects.filter(pk=data.get("customer") or 0).first()
    if customer:
        invoice.customer = customer
        invoice.customer_name = data.get("customer_name") or customer.name
        invoice.customer_address = data.get("customer_address", customer.address)
        invoice.customer_phone = data.get("customer_phone", customer.phone)
        invoice.customer_email = data.get("customer_email", customer.email)
        invoice.customer_gstin = data.get("customer_gstin", customer.gstin)
    else:
        for field in ("customer_name", "customer_address", "customer_phone", "customer_email", "customer_gstin"):
            if field in data:
                setattr(invoice, field, data.get(field) or "")
    if data.get("date"):
        invoice.date = _parse_date(data["date"]) or invoice.date


class InvoiceListAPI(APIView):
    """GET ?status=draft|pending|paid&search=&date_from=&date_to= / POST new (draft) invoice."""

    permission_classes = [IsOffice]

    def get(self, request):
        qs = Invoice.objects.all()
        status = request.query_params.get("status")
        if status:
            qs = qs.filter(status__in=status.split(","))
        date_from = _parse_date(request.query_params.get("date_from"))
        date_to = _parse_date(request.query_params.get("date_to"))
        if date_from:
            qs = qs.filter(date__gte=date_from)
        if date_to:
            qs = qs.filter(date__lte=date_to)
        qs = search_filter(qs, request.query_params.get("search"),
                           ["code", "customer__code", "customer_name", "customer_phone", "date"])
        return Response(InvoiceRowSerializer(qs, many=True).data)

    def post(self, request):
        invoice = Invoice()
        _apply_customer(invoice, request.data)
        if not invoice.customer_name:
            return error("Select the customer first.")
        invoice.save()
        invoice.recalculate()
        return Response(InvoiceSerializer(invoice).data, status=201)


class InvoiceMetaAPI(APIView):
    """Next invoice number, next instant-bill reference and known HSN codes."""

    permission_classes = [IsOffice]

    def get(self, request):
        hsn = (InvoiceItem.objects.exclude(hsn_code="").order_by("hsn_code")
               .values_list("hsn_code", flat=True).distinct())
        return Response({
            "next_code": numbering.peek("invoice"),
            "next_instant_ref": InstantCounter.peek(),
            "hsn_codes": list(hsn),
            "customers": list(Customer.objects.values("id", "code", "name", "phone", "address", "email", "gstin")),
        })


class BillableOrdersAPI(APIView):
    """Orders of a customer whose payment is pending and that are not on any bill yet."""

    permission_classes = [IsOffice]

    def get(self, request):
        customer = request.query_params.get("customer")
        qs = Order.objects.filter(is_quote=False, payment_status=PENDING, invoice_item__isnull=True)
        if customer:
            qs = qs.filter(customer_id=customer)
        rows = [{"id": o.id, "code": o.code, "job_title": o.job_title, "copies": o.copies, "rate": o.rate, "total": o.total,
                 "description": o.description} for o in qs.order_by("id")]
        return Response(rows)


class InvoiceDetailAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request, number):
        invoice = Invoice.objects.filter(pk=number).first()
        if not invoice:
            return error("Invoice not found.", 404)
        return Response(InvoiceSerializer(invoice).data)

    def put(self, request, number):
        invoice = Invoice.objects.filter(pk=number).first()
        if not invoice:
            return error("Invoice not found.", 404)
        if invoice.status == Invoice.STATUS_PAID:
            return error("A paid invoice cannot be changed.")
        _apply_customer(invoice, request.data)
        invoice.save()
        return Response(InvoiceSerializer(invoice).data)

    @transaction.atomic
    def delete(self, request, number):
        invoice = Invoice.objects.filter(pk=number).first()
        if not invoice:
            return error("Invoice not found.", 404)
        if invoice.status == Invoice.STATUS_PAID:
            return error("A paid invoice cannot be deleted.")
        Order.objects.filter(invoice_item__invoice=invoice).update(payment_status=PENDING)
        invoice.delete()
        return Response({"detail": "The invoice has been deleted. Its orders are back in billing."})


REQUIRED_ITEM_FIELDS = {"item_name": "Item name", "hsn_code": "HSN code", "quantity": "Qty", "rate": "Item rate",
                        "value": "Item value", "tax_percent": "Tax"}


def _item_problem(data):
    missing = [label for key, label in REQUIRED_ITEM_FIELDS.items() if str(data.get(key, "")).strip() == ""]
    if missing:
        return "Please fill all fields to proceed: " + ", ".join(missing)
    return None


def _fill_item(item, data):
    """Copy the editable values of a bill line from the request and work out tax and net amount."""
    item.item_name = data.get("item_name", "").strip()
    # the description is kept for reference on screen only (it is not printed on the bill)
    item.description = (data.get("description") or "").strip()
    item.hsn_code = str(data.get("hsn_code", "")).strip()
    item.quantity = to_decimal(data.get("quantity"))
    item.rate = to_decimal(data.get("rate"))
    item.value = to_decimal(data.get("value"))
    item.tax_percent = to_decimal(data.get("tax_percent"))
    item.compute()


def _order_for(invoice, data, item=None):
    """The work order a line is for. Returns (order, error message)."""
    order = Order.objects.filter(pk=data.get("order") or 0, is_quote=False).first()
    if not order:
        return None, "Select the order number."
    billed = InvoiceItem.objects.filter(order=order).exclude(pk=item.pk if item else None).first()
    if billed and billed.invoice_id != invoice.number:
        return None, f"Order {order.code} is already billed on invoice {billed.invoice.code}."
    if billed and item is not None:
        return None, f"Order {order.code} is already on this bill."
    return order, None


def _release(order):
    """An order taken off a bill goes back to the customer's billing list."""
    if order is not None:
        order.payment_status = PENDING
        order.save(update_fields=["payment_status", "updated_at"])


def _open_invoice(number):
    invoice = Invoice.objects.select_for_update().filter(pk=number).first()
    if not invoice:
        return None, error("Invoice not found.", 404)
    if invoice.status == Invoice.STATUS_PAID:
        return None, error("A paid invoice cannot be changed.")
    return invoice, None


class InvoiceItemsAPI(APIView):
    """POST a new line to the bill. Re-posting an order already on this bill updates it."""

    permission_classes = [IsOffice]

    @transaction.atomic
    def post(self, request, number):
        invoice, problem = _open_invoice(number)
        if problem:
            return problem
        data = request.data
        message = _item_problem(data)
        if message:
            return error(message)

        order = None
        item = None
        if data.get("instant"):
            reference = InstantCounter.take()
        else:
            order, message = _order_for(invoice, data)
            if message:
                return error(message)
            item = InvoiceItem.objects.filter(order=order).first()
            reference = order.code

        item = item or InvoiceItem(invoice=invoice, order=order, reference=reference)
        _fill_item(item, data)
        created = item.pk is None
        item.save()
        invoice.recalculate()
        message = "Item added successfully." if created else "Item updated successfully."
        return Response({"detail": message, "item_id": item.pk, "invoice": InvoiceSerializer(invoice).data},
                        status=201 if created else 200)


class InvoiceItemDetailAPI(APIView):
    """PUT changes one line in place (edited in the bill table); DELETE removes it."""

    permission_classes = [IsOffice]

    @transaction.atomic
    def put(self, request, number, item_id):
        invoice, problem = _open_invoice(number)
        if problem:
            return problem
        item = InvoiceItem.objects.select_related("order").filter(pk=item_id, invoice=invoice).first()
        if not item:
            return error("Item not found.", 404)
        data = request.data
        message = _item_problem(data)
        if message:
            return error(message)
        if data.get("instant"):
            if item.order is not None:  # a work-order line turned into an instant item
                _release(item.order)
                item.order = None
                item.reference = InstantCounter.take()
        elif item.order is None or str(item.order_id) != str(data.get("order")):
            order, message = _order_for(invoice, data, item)
            if message:
                return error(message)
            _release(item.order)
            item.order = order
            item.reference = order.code
        _fill_item(item, data)
        item.save()
        invoice.recalculate()
        return Response({"detail": "Item updated successfully.", "item_id": item.pk,
                         "invoice": InvoiceSerializer(invoice).data})

    @transaction.atomic
    def delete(self, request, number, item_id):
        item = InvoiceItem.objects.select_related("invoice", "order").filter(pk=item_id, invoice_id=number).first()
        if not item:
            return error("Item not found.", 404)
        if item.invoice.status == Invoice.STATUS_PAID:
            return error("A paid invoice cannot be changed.")
        _release(item.order)
        invoice = item.invoice
        item.delete()
        invoice.recalculate()
        return Response({"detail": "Item removed. The order will reappear in this customer's billing list.",
                         "invoice": InvoiceSerializer(invoice).data})


class InvoiceSaveAPI(APIView):
    """Finalise the bill: it now waits for payment (old Save / Print)."""

    permission_classes = [IsOffice]

    def post(self, request, number):
        invoice = Invoice.objects.filter(pk=number).first()
        if not invoice:
            return error("Invoice not found.", 404)
        if not invoice.items.exists():
            return error("Add at least one item before saving the bill.")
        if invoice.status == Invoice.STATUS_DRAFT:
            invoice.status = Invoice.STATUS_PENDING
            invoice.save(update_fields=["status", "updated_at"])
        invoice.recalculate()
        return Response({"detail": "Bill saved.", "invoice": InvoiceSerializer(invoice).data})


class InvoicePayAPI(APIView):
    """Record payment: the bill and all its orders are marked paid (old Payment screen)."""

    permission_classes = [IsOffice]

    @transaction.atomic
    def post(self, request, number):
        invoice = Invoice.objects.select_for_update().filter(pk=number).first()
        if not invoice:
            return error("Invoice not found.", 404)
        if invoice.status == Invoice.STATUS_PAID:
            return error("This bill is already paid.")
        if not invoice.items.exists():
            return error("This bill has no items.")
        invoice.status = Invoice.STATUS_PAID
        invoice.paid_on = timezone.localdate()
        invoice.save(update_fields=["status", "paid_on", "updated_at"])
        for order in Order.objects.filter(invoice_item__invoice=invoice):
            order.payment_status = FINISHED
            order.save(update_fields=["payment_status", "updated_at"])
            order.check_completed()
        return Response({"detail": f"Payment for bill {invoice.code} has been recorded.",
                         "invoice": InvoiceSerializer(invoice).data})


# --------------------------------------------------------------- estimates ---
class EstimateListAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request):
        qs = search_filter(Estimate.objects.all(), request.query_params.get("search"), ["code", "party_name"])
        return Response(EstimateSerializer(qs[:200], many=True).data)

    def post(self, request):
        name = (request.data.get("party_name") or "").strip()
        if not name:
            return error("Enter the party name.")
        estimate = Estimate.objects.create(party_name=name)
        return Response(EstimateSerializer(estimate).data, status=201)


class EstimateDetailAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request, pk):
        estimate = Estimate.objects.filter(pk=pk).first()
        if not estimate:
            return error("Estimate not found.", 404)
        return Response(EstimateSerializer(estimate).data)

    def put(self, request, pk):
        estimate = Estimate.objects.filter(pk=pk).first()
        if not estimate:
            return error("Estimate not found.", 404)
        name = (request.data.get("party_name") or "").strip()
        if name:
            estimate.party_name = name
            estimate.save(update_fields=["party_name"])
        return Response(EstimateSerializer(estimate).data)

    def delete(self, request, pk):
        Estimate.objects.filter(pk=pk).delete()
        return Response({"detail": "Estimate cleared."})


class EstimateItemsAPI(APIView):
    permission_classes = [IsOffice]

    def post(self, request, pk):
        estimate = Estimate.objects.filter(pk=pk).first()
        if not estimate:
            return error("Estimate not found.", 404)
        if not (request.data.get("product_name") or "").strip() or request.data.get("rate") in (None, ""):
            return error("Please fill all fields.")
        quantity = to_decimal(request.data.get("quantity"))
        rate = to_decimal(request.data.get("rate"))
        amount = request.data.get("amount")
        amount = to_decimal(amount) if amount not in (None, "") else quantity * rate
        EstimateItem.objects.create(estimate=estimate, product_name=request.data["product_name"].strip(),
                                    quantity=quantity, rate=rate, amount=amount)
        estimate.recalculate()
        return Response(EstimateSerializer(estimate).data, status=201)


class EstimateItemDetailAPI(APIView):
    permission_classes = [IsOffice]

    def delete(self, request, pk, item_id):
        estimate = Estimate.objects.filter(pk=pk).first()
        if not estimate:
            return error("Estimate not found.", 404)
        EstimateItem.objects.filter(pk=item_id, estimate=estimate).delete()
        estimate.recalculate()
        return Response(EstimateSerializer(estimate).data)
