from django.http import JsonResponse
from django.urls import path, re_path

from platform_api import views
from platform_api import library
from platform_api.openapi import OpenAPIView


def not_found(request):
    return JsonResponse({"status": False, "error": {"code": "NOT_FOUND", "message": "接口不存在", "details": None},
                         "requestId": getattr(request, "request_id", "")}, status=404)

urlpatterns = [
    path("health", views.HealthView.as_view()),
    path("api/v1/openapi.json", OpenAPIView.as_view()),
    path("api/v1/auth/token", views.TokenView.as_view()),
    path("api/v1/home", views.HomeView.as_view()),
    path("api/v1/library/components", library.ComponentListView.as_view()),
    path("api/v1/library/components/<uuid:component_id>", library.ComponentDetailView.as_view()),
    path("api/v1/library/components/<uuid:component_id>/versions", library.ComponentVersionsView.as_view()),
    path("api/v1/library/components/<uuid:component_id>/versions/<int:number>", library.ComponentVersionDetailView.as_view()),
    path("api/v1/library/components/<uuid:component_id>/disable", library.ComponentDisableView.as_view()),
    path("api/v1/screens", views.ScreenListView.as_view()),
    path("api/v1/screens/import", views.ImportView.as_view()),
    path("api/v1/screens/<uuid:screen_id>", views.ScreenDetailView.as_view()),
    path("api/v1/screens/<uuid:screen_id>/draft", views.DraftView.as_view()),
    path("api/v1/screens/<uuid:screen_id>/members", views.MembersView.as_view()),
    path("api/v1/screens/<uuid:screen_id>/export", views.ExportView.as_view()),
    path("api/v1/screens/<uuid:screen_id>/versions", views.VersionsView.as_view()),
    path("api/v1/screens/<uuid:screen_id>/versions/<uuid:version_id>", views.VersionDetailView.as_view()),
    path("api/v1/screens/<uuid:screen_id>/versions/<uuid:version_id>/restore", views.RestoreView.as_view()),
    path("api/v1/screens/<uuid:screen_id>/releases", views.ReleasesView.as_view()),
    path("api/v1/screens/<uuid:screen_id>/releases/<uuid:release_id>/disable", views.DisableReleaseView.as_view()),
    path("api/v1/runtime/releases/<uuid:release_id>", views.RuntimeReleaseView.as_view()),
    re_path(r"^.*$", not_found),
]
