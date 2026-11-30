from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("sessions", views.SessionViewSet, basename="session")
router.register("security-history", views.SecurityHistoryViewSet, basename="security-history")
router.register("users", views.UserAdminViewSet)
router.register("roles", views.RoleViewSet)
router.register("employees", views.EmployeeViewSet)
router.register("departments", views.DepartmentViewSet)
router.register("shifts", views.ShiftViewSet)
router.register("staff-activities", views.StaffActivityViewSet)
router.register("login-events", views.LoginEventAdminViewSet)

urlpatterns = [
    path("register/", views.RegisterView.as_view()),
    path("login/", views.LoginView.as_view()),
    path("refresh/", views.RefreshView.as_view()),
    path("logout/", views.LogoutView.as_view()),
    path("me/", views.MeView.as_view()),
    path("change-password/", views.ChangePasswordView.as_view()),
    path("password-reset/", views.PasswordResetRequestView.as_view()),
    path("password-reset/confirm/", views.PasswordResetConfirmView.as_view()),
    path("verify-phone/", views.VerifyPhoneView.as_view()),
    path("mfa/", views.MFAView.as_view()),
] + router.urls
