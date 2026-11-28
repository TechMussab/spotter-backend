from django.urls import path
from . import views

urlpatterns = [
    path('health/', views.health_check, name='health-check'),
    path('routes/preview/', views.route_preview, name='route-preview'),
    path('routes/analyze/', views.route_analyze, name='route-analyze'),
]
