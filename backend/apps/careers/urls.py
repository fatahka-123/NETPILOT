from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("profiles", views.SeekerProfileViewSet)
router.register("employers", views.EmployerViewSet)
router.register("jobs", views.JobListingViewSet)
router.register("applications", views.JobApplicationViewSet)
router.register("saved", views.SavedJobViewSet)
router.register("alerts", views.JobAlertViewSet)
router.register("freelance-services", views.FreelanceServiceViewSet)
router.register("client-inquiries", views.ClientInquiryViewSet)
router.register("reports", views.JobReportViewSet)
urlpatterns = [path("assistant/", views.CareerAssistantView.as_view())] + router.urls
