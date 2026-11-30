from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("customers", views.CustomerViewSet)
router.register("locations", views.ServiceLocationViewSet)
router.register("documents", views.IdentityDocumentViewSet)
router.register("equipment", views.CustomerEquipmentViewSet)
router.register("communications", views.CustomerNoteViewSet)
urlpatterns = router.urls
