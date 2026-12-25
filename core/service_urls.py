from django.urls import path
from .services import edit_service, delete_service
urlpatterns = [path('new/', edit_service, name='service_new'), path('<int:pk>/edit/', edit_service, name='service_edit'), path('<int:pk>/delete/', delete_service, name='service_delete')]
