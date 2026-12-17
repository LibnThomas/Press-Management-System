"""Small reusable APIView bases for simple master-data screens."""
from rest_framework.response import Response
from rest_framework.views import APIView

from . import numbering
from .api_utils import IsOffice, error, search_filter


class ListCreateAPI(APIView):
    """GET list (with ?search=) and POST create for one model."""

    permission_classes = [IsOffice]
    model = None
    serializer_class = None
    search_fields = []
    filter_fields = []  # exact-match query params, e.g. ["family"]

    def get_queryset(self):
        return self.model.objects.all()

    def get(self, request):
        qs = self.get_queryset()
        for field in self.filter_fields:
            value = request.query_params.get(field)
            if value:
                qs = qs.filter(**{f"{field}__iexact": value})
        qs = search_filter(qs, request.query_params.get("search"), self.search_fields)
        return Response(self.serializer_class(qs, many=True).data)

    def post(self, request):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save()
        return Response(self.serializer_class(obj).data, status=201)


class DetailAPI(APIView):
    """GET / PUT / DELETE one record by primary key."""

    permission_classes = [IsOffice]
    model = None
    serializer_class = None
    not_found = "Record not found."
    deleted = "The details have been deleted."

    def get_object(self, pk):
        return self.model.objects.filter(pk=pk).first()

    def get(self, request, pk):
        obj = self.get_object(pk)
        if not obj:
            return error(self.not_found, 404)
        return Response(self.serializer_class(obj).data)

    def put(self, request, pk):
        obj = self.get_object(pk)
        if not obj:
            return error(self.not_found, 404)
        serializer = self.serializer_class(obj, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, pk):
        obj = self.get_object(pk)
        if not obj:
            return error(self.not_found, 404)
        obj.delete()
        return Response({"detail": self.deleted})


class NextIdAPI(APIView):
    permission_classes = [IsOffice]
    model = None
    counter_name = None  # also the name of the numbering series

    def get(self, request):
        return Response({"next_code": numbering.peek(self.counter_name)})


class DistinctValuesAPI(APIView):
    """GET distinct non-empty values of some fields, for dropdown suggestions."""

    permission_classes = [IsOffice]
    model = None
    fields = []

    def get(self, request):
        data = {}
        for field in self.fields:
            values = (self.model.objects.exclude(**{field: ""}).order_by(field)
                      .values_list(field, flat=True).distinct())
            data[field] = list(values)
        return Response(data)
