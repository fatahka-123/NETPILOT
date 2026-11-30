from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("subscriptions", views.SubscriptionViewSet)
router.register("scheduled-changes", views.ScheduledChangeViewSet)
router.register("cancellations", views.CancellationRequestViewSet)
urlpatterns = router.urls
