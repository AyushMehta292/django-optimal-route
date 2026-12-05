from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer
from .services.geocoder import geocode_us_location
from .services.optimizer import plan_fuel_for_route
from .services.osrm import fetch_driving_route


def build_route_payload(start_query: str, finish_query: str) -> dict:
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

    return {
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


class RoutePlanAPIView(APIView):
    def post(self, request):
        serializer = RouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = build_route_payload(
            serializer.validated_data["start"],
            serializer.validated_data["finish"],
        )
        return Response(payload, status=status.HTTP_200_OK)
