from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("partners", views.PartnerViewSet)
router.register("tiers", views.ResellerTierViewSet)
router.register("commissions", views.CommissionViewSet)
router.register("settlements", views.SettlementViewSet)
router.register("training", views.TrainingMaterialViewSet)
urlpatterns = router.urls
