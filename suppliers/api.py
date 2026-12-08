from django.db.models import Count
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api_utils import IsOffice, error, search_filter
from core.generic_api import DetailAPI, DistinctValuesAPI, ListCreateAPI, NextIdAPI
from core.models import Counter

from .models import (InkSupplier, MaterialSupplier, PaperCatalog, PaperProduct, PaperSellingPrice,
                     PaperSupplier, PrintingProvider)
from .serializers import (InkSupplierSerializer, MaterialSupplierSerializer, PaperCatalogSerializer,
                          PaperProductRowSerializer, PaperProductSerializer, PaperSellingPriceSerializer,
                          PaperSupplierSerializer, PrintingProviderSerializer)


# ------------------------------------------------------------------ paper ---
class PaperProductListAPI(APIView):
    """GET flat list of supplier products (?family=&paper=&search=) / POST new product."""

    permission_classes = [IsOffice]

    def get(self, request):
        qs = PaperProduct.objects.select_related("supplier")
        family = request.query_params.get("family")
        paper = request.query_params.get("paper")
        if family:
            qs = qs.filter(family__iexact=family)
        if paper:
            qs = qs.filter(paper__iexact=paper)
        qs = search_filter(qs, request.query_params.get("search"),
                           ["supplier__id", "supplier__name", "supplier__phone", "family", "paper"])
        return Response(PaperProductRowSerializer(qs, many=True).data)

    def post(self, request):
        serializer = PaperProductSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        product = serializer.save()
        return Response(PaperProductSerializer(product).data, status=201)


class PaperProductDetailAPI(DetailAPI):
    model = PaperProduct
    serializer_class = PaperProductSerializer
    not_found = "Paper product not found."
    deleted = "The paper product has been deleted."


class PaperSupplierListAPI(ListCreateAPI):
    model = PaperSupplier
    serializer_class = PaperSupplierSerializer
    search_fields = ["id", "name", "phone", "place"]


class PaperSupplierDetailAPI(DetailAPI):
    model = PaperSupplier
    serializer_class = PaperSupplierSerializer
    not_found = "Supplier not found."
    deleted = "The supplier and all of its products have been deleted."


class PaperNextIdsAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request):
        return Response({
            "supplier_id": Counter.peek("paper_supplier", PaperSupplier),
            "product_id": Counter.peek("paper_product", PaperProduct),
        })


class PaperCatalogAPI(APIView):
    """GET families and papers (?family= limits papers) / POST {family, paper}."""

    permission_classes = [IsOffice]

    def get(self, request):
        family = request.query_params.get("family")
        families = list(PaperCatalog.objects.order_by("family").values_list("family", flat=True).distinct())
        papers_qs = PaperCatalog.objects.all()
        if family:
            papers_qs = papers_qs.filter(family__iexact=family)
        papers = list(papers_qs.order_by("paper").values_list("paper", flat=True).distinct())
        return Response({"families": families, "papers": papers,
                         "items": PaperCatalogSerializer(PaperCatalog.objects.all(), many=True).data})

    def post(self, request):
        family = (request.data.get("family") or "").strip()
        paper = (request.data.get("paper") or "").strip()
        if not family or not paper:
            return error("Family and paper are required.")
        obj, created = PaperCatalog.objects.get_or_create(family=family, paper=paper)
        return Response(PaperCatalogSerializer(obj).data, status=201 if created else 200)


# -------------------------------------------------------------------- ink ---
class InkListAPI(ListCreateAPI):
    model = InkSupplier
    serializer_class = InkSupplierSerializer
    search_fields = ["id", "name", "phone", "family", "colour"]
    filter_fields = ["family", "colour"]


class InkDetailAPI(DetailAPI):
    model = InkSupplier
    serializer_class = InkSupplierSerializer
    not_found = "Ink supplier not found."


class InkNextIdAPI(NextIdAPI):
    model = InkSupplier
    counter_name = "ink_supplier"


class InkLookupsAPI(DistinctValuesAPI):
    model = InkSupplier
    fields = ["family", "colour"]


# --------------------------------------------------------------- printers ---
class PrinterListAPI(ListCreateAPI):
    model = PrintingProvider
    serializer_class = PrintingProviderSerializer
    search_fields = ["id", "name", "phone", "firm", "machine"]
    filter_fields = ["firm", "machine"]


class PrinterDetailAPI(DetailAPI):
    model = PrintingProvider
    serializer_class = PrintingProviderSerializer
    not_found = "Printing provider not found."


class PrinterNextIdAPI(NextIdAPI):
    model = PrintingProvider
    counter_name = "printing_provider"


class PrinterLookupsAPI(DistinctValuesAPI):
    model = PrintingProvider
    fields = ["firm", "machine"]


# -------------------------------------------------------------- materials ---
class MaterialListAPI(ListCreateAPI):
    model = MaterialSupplier
    serializer_class = MaterialSupplierSerializer
    search_fields = ["id", "name", "phone", "product_name"]


class MaterialDetailAPI(DetailAPI):
    model = MaterialSupplier
    serializer_class = MaterialSupplierSerializer
    not_found = "Material supplier not found."


class MaterialNextIdAPI(NextIdAPI):
    model = MaterialSupplier
    counter_name = "material_supplier"


# ----------------------------------------------------------- paper prices ---
class PaperPriceListAPI(APIView):
    """Paper selling price list used by the Print Estimate calculator.

    POST {paper, rate} adds the paper or updates its rate.
    """

    def get_permissions(self):
        # every logged-in user may read prices (calculator); only office staff edit
        if self.request.method == "GET":
            return super().get_permissions()
        return [IsOffice()]

    def get(self, request):
        return Response(PaperSellingPriceSerializer(PaperSellingPrice.objects.all(), many=True).data)

    def post(self, request):
        paper = (request.data.get("paper") or "").strip()
        if not paper:
            return error("Select or type the paper.")
        serializer = PaperSellingPriceSerializer(data={"paper": paper, "rate": request.data.get("rate") or 0})
        serializer.is_valid(raise_exception=True)
        obj, created = PaperSellingPrice.objects.update_or_create(
            paper=paper, defaults={"rate": serializer.validated_data["rate"]})
        return Response(PaperSellingPriceSerializer(obj).data, status=201 if created else 200)


class PaperPriceDetailAPI(DetailAPI):
    model = PaperSellingPrice
    serializer_class = PaperSellingPriceSerializer
    not_found = "Paper price not found."
    deleted = "The paper has been removed from the price list."


# ---------------------------------------------------------------- summary ---
class SupplierSummaryAPI(APIView):
    """All supplier types side by side (old 'Suppliers Details' screen)."""

    permission_classes = [IsOffice]

    def get(self, request):
        def rows(qs):
            return list(qs.values("id", "name", "phone"))

        return Response({
            "ink": rows(InkSupplier.objects.all()),
            "printers": rows(PrintingProvider.objects.all()),
            "paper": list(PaperSupplier.objects.annotate(products_count=Count("products"))
                          .values("id", "name", "phone", "products_count")),
            "materials": rows(MaterialSupplier.objects.all()),
        })
