from urllib.parse import urlencode

from django.conf import settings
from django.views.generic import TemplateView
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer
from .services.geocoder import (
    LocationNotFoundError,
    OutsideUSBoundsError,
    geocode_us_location,
)
from .services.optimizer import UnreachableRouteError, plan_fuel_for_route
from .services.osrm import RoutingServiceError, fetch_driving_route


def build_route_payload(start_query: str, finish_query: str, map_url: str | None = None) -> dict:
    start_pt = geocode_us_location(start_query)
    finish_pt = geocode_us_location(finish_query)

    route = fetch_driving_route(start_pt, finish_pt)
    plan = plan_fuel_for_route(
        coordinates=route.coordinates,
        total_distance_miles=route.distance_miles,
        max_range_miles=settings.VEHICLE_MAX_RANGE_MILES,
        mpg=settings.VEHICLE_MPG,
        base_corridor_miles=settings.ROUTE_CORRIDOR_MILES,
    )

    payload = {
        "start": {
            "query": start_pt.query,
            "label": start_pt.label,
            "latitude": round(start_pt.latitude, 6),
            "longitude": round(start_pt.longitude, 6),
        },
        "finish": {
            "query": finish_pt.query,
            "label": finish_pt.label,
            "latitude": round(finish_pt.latitude, 6),
            "longitude": round(finish_pt.longitude, 6),
        },
        "route": {
            "distance_miles": round(route.distance_miles, 2),
            "duration_hours": round(route.duration_seconds / 3600.0, 2),
            "geometry": route.geometry,
        },
        "fuel_summary": {
            "total_fuel_cost_usd": plan.total_cost_usd,
            "total_gallons": plan.total_gallons,
            "average_price_per_gallon": plan.average_price_per_gallon,
            "mpg": settings.VEHICLE_MPG,
            "max_range_miles": settings.VEHICLE_MAX_RANGE_MILES,
            "stops_count": len(plan.stops),
        },
        "fuel_stops": [
            {
                "opis_id": stop.station.opis_id,
                "name": stop.station.name,
                "address": stop.station.address,
                "city": stop.station.city,
                "state": stop.station.state,
                "retail_price": round(stop.station.retail_price, 4),
                "gallons_to_fill": stop.gallons_to_fill,
                "cost_usd": stop.cost_usd,
                "mile_marker": round(stop.station.mile_marker, 1),
                "distance_from_route_miles": stop.station.distance_from_route_miles,
                "latitude": round(stop.station.latitude, 6),
                "longitude": round(stop.station.longitude, 6),
            }
            for stop in plan.stops
        ],
    }

    if map_url:
        payload["map_url"] = map_url
    return payload


class RoutePlanAPIView(APIView):
    def _handle(self, request, raw_data):
        serializer = RouteRequestSerializer(data=raw_data)
        serializer.is_valid(raise_exception=True)

        start = serializer.validated_data["start"]
        finish = serializer.validated_data["finish"]
        map_qs = urlencode({"start": start, "finish": finish})
        map_url = request.build_absolute_uri(f"/map/?{map_qs}")

        try:
            payload = build_route_payload(start, finish, map_url=map_url)
        except (LocationNotFoundError, OutsideUSBoundsError) as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except UnreachableRouteError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except RoutingServiceError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        return Response(payload, status=status.HTTP_200_OK)

    def post(self, request):
        return self._handle(request, request.data)

    def get(self, request):
        return self._handle(request, request.query_params)


class MapView(TemplateView):
    template_name = "routing/map.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["initial_start"] = self.request.GET.get("start", "").strip()
        ctx["initial_finish"] = self.request.GET.get("finish", "").strip()
        return ctx
