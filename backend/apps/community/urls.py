from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("posts", views.PostViewSet)
router.register("listings", views.CommunityListingViewSet)
router.register("events", views.EventViewSet)
router.register("polls", views.PollViewSet)
router.register("comments", views.CommentViewSet)
router.register("businesses", views.LocalBusinessViewSet)
router.register("business-reviews", views.BusinessReviewViewSet)
router.register("feedback", views.CommunityFeedbackViewSet)
router.register("flags", views.ContentFlagViewSet)
urlpatterns = router.urls
