from rest_framework.response import Response
from rest_framework.views import APIView

from core.api_utils import IsOffice, error, search_filter
from core.models import Counter

from .models import Customer
from .serializers import CustomerSerializer


class CustomerListAPI(APIView):
    """GET ?search= (ID, name or phone) / POST new customer."""

    permission_classes = [IsOffice]

    def get(self, request):
        qs = search_filter(Customer.objects.all(), request.query_params.get("search"),
                           ["id", "name", "phone", "email", "gstin"])
        return Response(CustomerSerializer(qs, many=True).data)

    def post(self, request):
        serializer = CustomerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        customer = serializer.save()
        return Response(CustomerSerializer(customer).data, status=201)


class CustomerNextIdAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request):
        return Response({"next_id": Counter.peek("customer", Customer)})


class CustomerDetailAPI(APIView):
    permission_classes = [IsOffice]

    def get(self, request, pk):
        customer = Customer.objects.filter(pk=pk).first()
        if not customer:
            return error("Customer not found.", 404)
        return Response(CustomerSerializer(customer).data)

    def put(self, request, pk):
        customer = Customer.objects.filter(pk=pk).first()
        if not customer:
            return error("Customer not found.", 404)
        serializer = CustomerSerializer(customer, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, pk):
        customer = Customer.objects.filter(pk=pk).first()
        if not customer:
            return error("Please select a customer to delete.", 404)
        customer.delete()
        return Response({"detail": "The customer has been deleted."})
