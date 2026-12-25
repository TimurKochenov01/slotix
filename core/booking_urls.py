from django.urls import path
from . import bookings
urlpatterns = [path('slots/', bookings.available_slots, name='available_slots'), path('new/', bookings.booking_edit, name='booking_new'), path('<int:pk>/', bookings.booking_edit, name='booking_edit'), path('staff/', bookings.staff_list, name='staff_list'), path('staff/new/', bookings.staff_edit, name='staff_new'), path('staff/<int:pk>/', bookings.staff_edit, name='staff_edit'), path('staff/<int:pk>/schedule/', bookings.staff_schedule, name='staff_schedule')]
