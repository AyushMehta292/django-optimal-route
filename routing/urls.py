from django.urls import path

from .views import RoutePlanAPIView

urlpatterns = [
    path("api/route/", RoutePlanAPIView.as_view(), name="route-plan"),
]
