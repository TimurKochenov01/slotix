"""Track deltas in the cumulative paid field from the moment it is edited."""
from decimal import Decimal
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from .models import Business,WorkOrder,WorkOrderPayment

@transaction.atomic
def save_order(order,**kwargs):
    Business.objects.filter(pk=order.business_id).update(name=F('name'))
    previous=WorkOrder.objects.select_for_update().filter(pk=order.pk,business_id=order.business_id).first() if order.pk else None
    old=previous.paid if previous else Decimal(0)
    order.save(**kwargs)
    if previous and old and not order.order_payments.exists():
        # Pre-update paid totals have no individual dates. Preserve the old
        # reporting convention but identify the entry as legacy.
        WorkOrderPayment.objects.create(order=order,amount=old,day=(previous.completed_on or previous.day) if previous.status=='done' else previous.day,legacy=True)
    if order.paid!=old:
        WorkOrderPayment.objects.create(order=order,amount=order.paid-old,day=timezone.localdate())
    return order
