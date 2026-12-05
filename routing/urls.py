from django.urls import path

from .views import MapView, RoutePlanAPIView

urlpatterns = [
    path("", MapView.as_view(), name="home"),
    path("map/", MapView.as_view(), name="route-map"),
    path("api/route/", RoutePlanAPIView.as_view(), name="route-plan"),
]
