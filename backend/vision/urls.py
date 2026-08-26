from rest_framework.routers import DefaultRouter

from django.urls import path

from .views import VisionReadViewSet, wake_reader

router = DefaultRouter()
router.register("reads", VisionReadViewSet, basename="visionread")

urlpatterns = router.urls + [
    path("readers/<str:name>/wake/", wake_reader, name="vision-wake-reader"),
]
