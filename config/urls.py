from django.contrib import admin
from django.urls import path
from core.views import home, telegram_auth
urlpatterns = [path('admin/', admin.site.urls), path('', home), path('auth/telegram/', telegram_auth)]
from django.urls import include, path
urlpatterns += [path('services/', include('core.service_urls'))]
from django.urls import include, path
urlpatterns += [path('clients/', include('core.client_urls'))]
from django.urls import include, path
urlpatterns += [path('bookings/', include('core.booking_urls'))]

from core.public_booking import public_booking, public_booking_done
from django.conf import settings
from django.conf.urls.static import static

urlpatterns += [
    path('book/<slug:slug>/', public_booking, name='public_booking'),
    path('book/<slug:slug>/done/', public_booking_done, name='public_booking_done'),
]
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

from core.analytics import analytics

urlpatterns += [path("analytics/", analytics, name="analytics")]

from core.subscriptions import subscription

urlpatterns += [path("subscription/", subscription, name="subscription")]

from core.platform_admin import platform_dashboard

urlpatterns += [path('platform/', platform_dashboard, name='platform_dashboard')]

from core.booking_actions import booking_action, customer_manage, expenses
urlpatterns += [
    path('bookings/<int:pk>/action/', booking_action, name='booking_action'),
    path('manage-booking/<str:token>/', customer_manage, name='customer_manage'),
    path('expenses/', expenses, name='expenses'),
]

from core.workspaces import workspaces, new_workspace
urlpatterns += [path('workspaces/', workspaces, name='workspaces'), path('workspaces/new/', new_workspace, name='new_workspace')]

from core.modules import module_settings, appearance_settings
urlpatterns += [path('modules/', module_settings, name='module_settings')]

from core.workspaces import delete_workspace
urlpatterns += [path("workspaces/<int:pk>/delete/", delete_workspace, name="delete_workspace")]

from core.stock import stock
urlpatterns += [path('stock/', stock, name='stock')]
from core.workorders import workorders, completed_work
urlpatterns += [path("completed-work/",completed_work,name="completed_work")]
urlpatterns += [path('orders/',workorders,name='workorders'),path('orders/<int:pk>/',workorders,name='workorder_edit')]

from core.suggestions import suggestions
urlpatterns += [path('api/suggestions/', suggestions, name='suggestions')]

urlpatterns += [path("appearance/", appearance_settings, name="appearance_settings")]

from core.ai_views import ai_chat
urlpatterns += [path('ai/', ai_chat, name='ai_chat')]

from core.extended import extended
urlpatterns += [path('section/<str:key>/', extended, name='extended_module')]

from core.payroll import payroll
urlpatterns += [path('payroll/', payroll, name='payroll')]

from core.groups import groups
urlpatterns += [path('groups/', groups, name='groups')]

from core.repair import repair_orders
urlpatterns += [path('repair-orders/', repair_orders, name='repair_orders')]

from core.loyalty import loyalty
urlpatterns += [path('loyalty/', loyalty, name='loyalty')]

from core.visits_rental import visits, rentals
urlpatterns += [path('visits/', visits, name='visits'), path('rentals/', rentals, name='rentals')]

from core import constructor_views as cv
urlpatterns += [
    path('constructor/',cv.constructor_home,name='constructor_home'),
    path('constructor/<str:key>/schema/',cv.schema,name='custom_schema'),
    path('custom/<str:key>/',cv.section_page,name='custom_section'),
    path('custom/<str:key>/new/',cv.record_page,name='custom_record_new'),
    path('custom/<str:key>/<int:pk>/',cv.record_page,name='custom_record'),
    path('constructor/files/<int:pk>/',cv.attachment,name='custom_attachment'),
    path('tasks/',cv.tasks,name='custom_tasks'),
]
from core.stock_documents import stock_documents
urlpatterns += [path('stock-documents/',stock_documents,name='stock_documents')]

from core import operations_views as ov
urlpatterns += [
    path('operations/',ov.hub,name='outlets'),
    path('operations/<int:rid>/',ov.hub,name='operations'),
    path('operations/print/<int:pk>/',ov.paper,name='op_paper'),
    path('operations/report/<str:key>/',ov.report,name='op_report'),
]

from core.system40 import layout
urlpatterns += [path('modules/fields/',layout,name='layout40')]
