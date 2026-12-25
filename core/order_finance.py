from decimal import Decimal
from django.db.models import Q,Sum
from .models import WorkOrder,WorkOrderPayment

ZERO = Decimal('0')

def order_totals(business, start, end, *, client_id=None, client_name=None, status="all"):
    qs = WorkOrder.objects.filter(business=business) if business else WorkOrder.objects.none()
    if client_id is not None:
        qs = qs.filter(client_id=client_id)
    elif client_name is not None:
        qs = qs.filter(client__isnull=True, client_name__iexact=client_name)
    if status == "done":
        qs = qs.filter(status="done")
    elif status == "active":
        qs = qs.exclude(status__in=("done", "cancelled"))
    elif status == "cancelled":
        qs = qs.filter(status="cancelled")
    # Legacy orders without a payment journal keep their original reporting date.
    rows = list(qs.filter(Q(status='done', completed_on__range=(start,end)) | Q(status='done', completed_on__isnull=True, day__range=(start,end)) | Q(~Q(status='done'), day__range=(start,end))))
    result = dict(revenue=ZERO, expected=ZERO, debt=ZERO, completed_value=ZERO, total=len(rows), completed=0, cancelled=0, planned_count=0, daily={}, forecast_daily={}, clients=set())
    tracked=set(WorkOrderPayment.objects.filter(order__in=qs).values_list('order_id',flat=True).distinct())
    for order in rows:
        if order.status == 'cancelled':
            result['cancelled'] += 1
            continue
        day = (order.completed_on or order.day) if order.status == 'done' else order.day
        remaining = max(ZERO, order.price-order.paid)
        if order.pk not in tracked:
            result['revenue'] += order.paid
            result['daily'][day] = result['daily'].get(day,ZERO)+order.paid
        result['expected'] += remaining
        result['forecast_daily'][day] = result['forecast_daily'].get(day,ZERO)+remaining
        if order.status == 'done':
            result['completed'] += 1
            result['completed_value'] += order.price
            # Debt is a balance, not a flow. Older orders remain outstanding.
            if order.client_id: result['clients'].add(order.client_id)
        else:
            result['planned_count'] += 1
    for payment in WorkOrderPayment.objects.filter(order__in=qs,day__range=(start,end)).values('day').annotate(amount=Sum('amount')):
        result['revenue']+=payment['amount']
        day=payment['day'];result['daily'][day]=result['daily'].get(day,ZERO)+payment['amount']
    if status in ('all','done'):
        balance_rows=qs.filter(status='done').filter(Q(completed_on__lte=end)|Q(completed_on__isnull=True,day__lte=end))
        result['debt']=sum((max(ZERO,o.price-o.paid) for o in balance_rows),ZERO)
    return result
