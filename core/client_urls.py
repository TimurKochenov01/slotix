from django.urls import path
from .clients import edit_client, client_detail, delete_client
urlpatterns = [path('new/', edit_client, name='client_new'), path('<int:pk>/', client_detail, name='client_detail'), path('<int:pk>/edit/', edit_client, name='client_edit'), path('<int:pk>/delete/', delete_client, name='client_delete')]
