from .workspaces import active_business
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Min, Sum, Q
from django.db.models.functions import TruncDate
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_exempt

from .models import Booking, Business, Expense, WorkOrder, Client
from .order_finance import order_totals


@login_required(login_url='/')
@xframe_options_exempt
def analytics(request):
    business = active_business(request)
    from .system40 import finance_panels
    return render(request, "analytics.html", finance_panels(business,analytics_context(business, request.GET)))

def analytics_context(business, params):
    today = timezone.localdate()
    period = params.get('period', 'week')
    end = today
    start = today - timedelta(days=6)
    error = ''
    if period == 'today':
        start = today
    elif period == 'yesterday':
        start = end = today - timedelta(days=1)
    elif period == 'month':
        start = today.replace(day=1)
    elif period == 'custom':
        try:
            start = date.fromisoformat(params.get('start', ''))
            end = date.fromisoformat(params.get('end', ''))
            if not 0 <= (end - start).days <= 365:
                raise ValueError
        except ValueError:
            start, end = today - timedelta(days=6), today
            error = 'Укажите корректный период не более 366 дней.'
    else:
        period = 'week'
    all_bookings = Booking.objects.filter(business=business) if business else Booking.objects.none()
    source = params.get('source','all')
    if source not in ('all','bookings','orders','groups','repair','visits','rental','sales','passes','gifts','expenses','payroll','procurement'): source='all'
    if source in ('orders','groups','repair','visits','rental','sales','passes','gifts','expenses','payroll','procurement'): all_bookings=all_bookings.none()
    status = params.get('status', 'all')
    if status not in ('all', 'done', 'active', 'cancelled'):
        status = 'all'
    clients = Client.objects.filter(business=business).order_by('name', 'pk') if business else Client.objects.none()
    client_options = [(str(c.pk), c.name + (' · ' + c.phone if c.phone else '')) for c in clients]
    manual_names = WorkOrder.objects.filter(business=business, client__isnull=True).exclude(client_name='').order_by('client_name').values_list('client_name', flat=True).distinct() if business else []
    client_options += [('name:' + n, n + ' (вручную)') for n in manual_names]
    from .adaptive import mode
    if mode(business)=='off':client_options=[]
    elif mode(business)=='manual':client_options=[x for x in client_options if x[0].startswith('name:')]
    client = params.get('client', '')
    if client not in dict(client_options):
        client = ''
    client_id = int(client) if client and not client.startswith('name:') else None
    client_name = client[5:] if client.startswith('name:') else None
    if client_id is not None:
        all_bookings = all_bookings.filter(client_id=client_id)
    elif client_name is not None:
        all_bookings = all_bookings.none()
    records = all_bookings.filter(start__date__range=(start, end))
    if status == 'done':
        records = records.filter(status='done')
    elif status == 'active':
        records = records.filter(status='planned')
    elif status == 'cancelled':
        records = records.filter(status='cancelled')
    done = records.filter(status='done')
    planned = records.filter(status='planned')
    total = records.count()
    completed = done.count()
    cancelled = records.filter(status='cancelled').count()
    from .models import BookingPayment
    scope=all_bookings.filter(status='done') if status in ('all','done') else all_bookings.none()
    received_scope=all_bookings.exclude(status='cancelled') if status=='all' else all_bookings.filter(status='planned') if status=='active' else scope
    payments=BookingPayment.objects.filter(booking__in=received_scope,day__range=(start,end))
    booking_value=done.aggregate(value=Sum('price'))['value'] or Decimal(0)
    revenue=payments.aggregate(value=Sum('amount'))['value'] or Decimal(0)
    expected=Decimal(0)
    pending_daily={}
    for appointment in planned.prefetch_related('payments'):
        remaining=max(Decimal(0),appointment.price-sum(x.amount for x in appointment.payments.all() if x.day<=end))
        expected+=remaining
        day=timezone.localtime(appointment.start).date()
        pending_daily[day]=pending_daily.get(day,Decimal(0))+remaining
    expenses = Expense.objects.filter(business=business, day__range=(start,end))
    from .finance_summary import expense_summary, payroll_balance
    payroll_spent, other_spent = expense_summary(business, start, end)
    if source != 'all' or client or status != 'all':
        payroll_spent = payroll_spent if source == 'payroll' and not client and status == 'all' else Decimal(0)
        other_spent = other_spent if source == 'expenses' and not client and status == 'all' else Decimal(0)
    cash_expenses = payroll_spent + other_spent
    purchase_paid=Decimal(0); supplier_debt=Decimal(0); purchase_value=Decimal(0)
    if source in ('all','procurement') and not client and status in ('all','done'):
        from .models import StockDocument, StockDocumentPayment
        docs=StockDocument.objects.filter(business=business,kind='purchase',status='posted',posted_on__lte=end)
        purchase_value=docs.filter(posted_on__gte=start).aggregate(v=Sum('total'))['v'] or Decimal(0)
        purchase_paid=StockDocumentPayment.objects.filter(document__in=docs,day__range=(start,end)).aggregate(v=Sum('amount'))['v'] or Decimal(0)
        supplier_debt=sum((max(Decimal(0),d.total-sum((p.amount for p in d.payments.all() if p.day<=end),Decimal(0))) for d in docs.prefetch_related('payments')),Decimal(0))
    spent = Decimal(0)
    if source in ("all","orders") and status in ("all","done"):
        from .models import Operation
        used=Operation.objects.filter(business=business,action="order",order__status="done",order__completed_on__range=(start,end))
        if client_id: used=used.filter(order__client_id=client_id)
        elif client_name: used=used.filter(order__client_name=client_name)
        spent+=sum(Decimal(op.data.get("material_cost","0")) for op in used)
    from .models import BookingMaterial
    spent += sum((row.quantity * row.unit_cost for row in BookingMaterial.objects.filter(booking__in=done)), Decimal('0'))
    planned_expenses = expenses.filter(planned=True).aggregate(value=Sum('amount'))['value'] or Decimal('0')
    if source not in ('all','expenses') or client or status != 'all': planned_expenses = Decimal(0)
    debt = sum((max(Decimal(0),o.price-sum((p.amount for p in o.payments.all() if p.day<=end),Decimal(0))) for o in scope.filter(start__date__lte=end).prefetch_related("payments")),Decimal(0))
    forecast_daily = pending_daily
    daily = dict(payments.values('day').annotate(value=Sum('amount')).order_by().values_list('day','value'))
    orders = order_totals(None if source in ('bookings','groups','repair','visits','rental','sales','passes','gifts','expenses','payroll','procurement') else business, start, end, client_id=client_id, client_name=client_name, status=status)
    completed_value = booking_value + orders['completed_value']
    revenue += orders['revenue']
    expected += orders['expected']
    debt += orders['debt']
    total += orders['total']
    completed += orders['completed']
    cancelled += orders['cancelled']
    for target, amounts in ((daily, orders['daily']), (forecast_daily, orders['forecast_daily'])):
        for day, amount in amounts.items():
            target[day] = target.get(day, Decimal('0')) + amount
    if source in ('all','sales','rental') and status in ('all','done') and client_name is None:
        from .models import RetailSale, RetailPayment, RetailReceipt
        sales=RetailSale.objects.filter(business=business)
        receipts=RetailReceipt.objects.filter(business=business,returned_on__isnull=True)
        payments=RetailPayment.objects.filter(receipt__business=business,day__range=(start,end))
        receipt_scope=RetailReceipt.objects.filter(business=business)
        if source=='rental':
            sales=sales.filter(receipt__rental__isnull=False); receipts=receipts.filter(rental__isnull=False); payments=payments.filter(receipt__rental__isnull=False); receipt_scope=receipt_scope.filter(rental__isnull=False)
        if client_id is not None:
            sales=sales.filter(client_id=client_id); receipts=receipts.filter(client_id=client_id); payments=payments.filter(receipt__client_id=client_id)
        for sale in sales.filter(day__range=(start,end)).exclude(returned=True,returned_on__isnull=True):
            completed_value+=sale.total; spent+=sale.quantity*sale.unit_cost
            if not sale.receipt_id:
                revenue+=sale.total; daily[sale.day]=daily.get(sale.day,Decimal(0))+sale.total
        for sale in sales.filter(returned_on__range=(start,end)):
            completed_value-=sale.total; spent-=sale.quantity*sale.unit_cost
            if not sale.receipt_id:
                revenue-=sale.total; daily[sale.returned_on]=daily.get(sale.returned_on,Decimal(0))-sale.total
        for receipt in receipt_scope.filter(day__range=(start,end)):
            if client_id is None or receipt.client_id==client_id: completed_value-=receipt.discount_amount+receipt.bonus_used
        for receipt in receipt_scope.filter(returned_on__range=(start,end)):
            if client_id is None or receipt.client_id==client_id: completed_value+=receipt.discount_amount+receipt.bonus_used
        for payment in payments:
            revenue+=payment.amount; daily[payment.day]=daily.get(payment.day,Decimal(0))+payment.amount
        historical=receipt_scope.filter(day__lte=end).filter(Q(returned_on__isnull=True)|Q(returned_on__gt=end))
        if client_id is not None: historical=historical.filter(client_id=client_id)
        for receipt in historical.prefetch_related('lines','payments'):
            balance=max(Decimal(0),receipt.total-sum((p.amount for p in receipt.payments.all() if p.day<=end),Decimal(0)))
            debt+=balance
            if start<=receipt.day: expected+=balance
    if source in ('all','gifts') and status in ('all','done') and client_name is None:
        from .models import GiftCertificate
        gifts=GiftCertificate.objects.filter(business=business,day__range=(start,end))
        if client_id is not None: gifts=gifts.filter(client_id=client_id)
        for gift in gifts:
            revenue+=gift.nominal
            daily[gift.day]=daily.get(gift.day,Decimal(0))+gift.nominal
    group_planned=0
    group_visitors=set()
    if source in ('all','groups') and client_name is None:
        from .models import GroupParticipant
        from .group_payments import paid as group_paid, history as group_history
        gp = GroupParticipant.objects.filter(session__business=business,session__start__date__range=(start,end)).select_related('session')
        if client_id is not None: gp=gp.filter(client_id=client_id)
        for p in gp:
            if status != 'all' and p.status != {'active':'planned','done':'done','cancelled':'cancelled'}[status]: continue
            day=timezone.localtime(p.session.start).date()
            total+=1
            if p.status=='done':
                completed+=1; completed_value+=p.price; group_visitors.add(p.client_id)
                expected+=max(Decimal(0),p.price-group_paid(p))
            elif p.status=='planned':
                group_planned+=1; expected+=p.price-group_paid(p); forecast_daily[day]=forecast_daily.get(day,Decimal(0))+p.price-group_paid(p)
            else: cancelled+=1
        payments=GroupParticipant.objects.filter(session__business=business)
        if client_id is not None: payments=payments.filter(client_id=client_id)
        if status!='all': payments=payments.filter(status={'active':'planned','done':'done','cancelled':'cancelled'}[status])
        for p in payments.select_related('session'):
            history=group_history(p)
            if p.status=='done' and timezone.localtime(p.session.start).date()<=end:
                debt+=max(Decimal(0),p.price-sum((Decimal(r['amount']) for r in history if r['day']<=str(end)),Decimal(0)))
            for r in history:
                day=date.fromisoformat(r['day']); amount=Decimal(r['amount'])
                if start<=day<=end: revenue+=amount; daily[day]=daily.get(day,Decimal(0))+amount
    if source in ('all','passes') and status in ('all','done') and client_name is None:
        from .models import ClientPass, PassPayment
        passes=ClientPass.objects.filter(business=business)
        if client_id is not None: passes=passes.filter(client_id=client_id)
        for payment in PassPayment.objects.filter(subscription__in=passes,day__range=(start,end)):
            revenue+=payment.amount
            daily[payment.day]=daily.get(payment.day,Decimal(0))+payment.amount
        for sub in passes.filter(day__lte=end).prefetch_related('payments'):
            received=sum((p.amount for p in sub.payments.all() if p.day<=end),Decimal(0))
            balance=max(Decimal(0),sub.price-received)
            debt+=balance
            if sub.day>=start:
                completed_value+=sub.price
                expected+=balance
                forecast_daily[sub.day]=forecast_daily.get(sub.day,Decimal(0))+balance
    if source in ('all','repair'):
        from .models import RepairOrder, RepairPayment
        repairs=RepairOrder.objects.filter(business=business).select_related('vehicle__client').prefetch_related('parts','payments')
        if client_id is not None: repairs=repairs.filter(vehicle__client_id=client_id)
        if client_name is not None: repairs=repairs.filter(vehicle__client__name__iexact=client_name)
        if status=='active': repairs=repairs.filter(status__in=['new','work'])
        elif status!='all': repairs=repairs.filter(status=status)
        for o in repairs:
            for p in o.payments.all():
                if start<=p.day<=end:
                    revenue+=p.amount; daily[p.day]=daily.get(p.day,Decimal(0))+p.amount
            day=o.completed_on or o.day
            if o.status=='done' and day<=end: debt+=max(Decimal(0),o.total-sum((p.amount for p in o.payments.all() if p.day<=end),Decimal(0)))
            if start<=day<=end:
                total+=1
                if o.status=='done':
                    completed+=1; completed_value+=o.total; spent+=sum((p.quantity*p.unit_cost for p in o.parts.all()),Decimal(0)); group_visitors.add(o.vehicle.client_id)
                elif o.status=='cancelled': cancelled+=1
                if o.status!='cancelled':
                    expected+=o.debt; forecast_daily[day]=forecast_daily.get(day,Decimal(0))+o.debt
    if source in ('all','visits','rental') and client_name is None:
        from .models import FieldVisit, RentalSession
        for kind, model in [('visits',FieldVisit),('rental',RentalSession)]:
            if source not in ('all',kind): continue
            qs=model.objects.filter(business=business).prefetch_related('payments')
            if kind=='visits': qs=qs.prefetch_related('materials')
            if client_id is not None: qs=qs.filter(client_id=client_id)
            for obj in qs:
                state=obj.status if kind=='visits' else ('done' if obj.ended else 'planned')
                if status!='all' and state!=('planned' if status=='active' else status): continue
                event_day=timezone.localtime((obj.completed_at or obj.start) if kind=='visits' else (obj.ended or obj.started)).date()
                if kind=='visits': value=obj.total
                elif obj.ended: value=obj.amount
                else:
                    from .visits_rental import rental_amount
                    value=rental_amount(obj,max(timezone.now(),obj.planned_end or timezone.now()))
                paid=sum((p.amount for p in obj.payments.all()),Decimal(0))
                for p in obj.payments.all():
                    if start<=p.day<=end:
                        revenue+=p.amount; daily[p.day]=daily.get(p.day,Decimal(0))+p.amount
                if state=='done' and event_day<=end: debt+=max(Decimal(0),value-sum((p.amount for p in obj.payments.all() if p.day<=end),Decimal(0)))
                if start<=event_day<=end:
                    total+=1
                    if state=='done':
                        completed+=1; completed_value+=value
                        if kind=='visits': spent+=obj.cost+sum((m.quantity*m.unit_cost for m in obj.materials.all()),Decimal(0))
                    elif state=='cancelled': cancelled+=1
                    else: group_planned+=1
                    if state!='cancelled':
                        expected+=max(Decimal(0),value-paid)
                        forecast_daily[event_day]=forecast_daily.get(event_day,Decimal(0))+max(Decimal(0),value-paid)
    if source in ('all','rental') and status in ('all','active') and client_name is None:
        from .models import RentalReservation, RentalSession
        from .visits_rental import rental_amount, tariff_snapshot
        from .modules import feature_enabled
        holds=RentalReservation.objects.filter(business=business,status='planned',start__date__range=(start,end)).select_related('room')
        if client_id is not None: holds=holds.filter(client_id=client_id)
        for hold in holds:
            temp=RentalSession(started=hold.start,rate=hold.rate,tariff_snapshot=tariff_snapshot(hold.room) if feature_enabled(business,'hourly','weekend') else {})
            value=rental_amount(temp,hold.end)
            expected+=value; total+=1; group_planned+=1
            day=timezone.localtime(hold.start).date()
            forecast_daily[day]=forecast_daily.get(day,Decimal(0))+value
    # Group long periods into weekly bars to keep the chart readable.
    step = 1 if (end - start).days < 31 else 7
    bars = []
    cursor = start
    while cursor <= end:
        value = sum((daily.get(cursor + timedelta(days=i), Decimal('0')) for i in range(step) if cursor + timedelta(days=i) <= end), Decimal('0'))
        forecast = sum((forecast_daily.get(cursor + timedelta(days=i), Decimal('0')) for i in range(step) if cursor + timedelta(days=i) <= end), Decimal('0'))
        bars.append({'label': cursor.strftime('%d.%m'), 'value': value, 'forecast': forecast})
        cursor += timedelta(days=step)
    peak = max(Decimal(1),max((bar['value'] + bar['forecast'] for bar in bars), default=0))
    for bar in bars:
        bar['height'] = max(0,int(bar['value'] / peak * 100))
        bar['forecast_height'] = int(bar['forecast'] / peak * 100)
    visitors = set(done.values_list('client_id', flat=True)) | orders['clients'] | group_visitors
    first = {row['client_id']: timezone.localtime(row['first']).date() for row in all_bookings.filter(status='done').values('client_id').annotate(first=Min('start')).order_by()}
    for client_id, day, completed_on in WorkOrder.objects.filter(business=business,status='done',client__isnull=False).values_list('client_id','day','completed_on'):
        day = completed_on or day
        first[client_id] = min(first.get(client_id, day), day)
    from .models import GroupParticipant
    for cid, dt in GroupParticipant.objects.filter(session__business=business,status='done').values_list('client_id','session__start'):
        day=timezone.localtime(dt).date(); first[cid]=min(first.get(cid,day),day)
    new = sum(start <= first[c] <= end for c in visitors if c in first)
    return {
        'extra_sources': [('passes','Абонементы'),('gifts','Сертификаты'),('expenses','Расходы'),('payroll','Зарплата'),('procurement','Закупки')], 'business': business, 'source':source, 'status':status, 'client':client, 'client_options':client_options, 'filtered':bool(client or status != 'all' or source != 'all'), 'period': period, 'start': start, 'end': end,
        'error': error, 'revenue': revenue, 'expected': expected,
        'forecast_total': revenue+expected, 'spent': spent, 'planned_expenses': planned_expenses, 'profit': completed_value-spent-cash_expenses, 'forecast_profit': revenue+expected-spent-cash_expenses-planned_expenses, 'cash_expenses': cash_expenses+purchase_paid, 'purchase_paid':purchase_paid,'purchase_value':purchase_value,'supplier_debt':supplier_debt, 'payroll_spent': payroll_spent, 'other_spent': other_spent, 'cash_balance': revenue-cash_expenses-purchase_paid, 'debt': debt, 'payroll_debt': payroll_balance(business,end) if source in ('all','payroll') and not client and status=='all' else None, 'planned_count': planned.count()+orders['planned_count']+group_planned, 'completed_value': completed_value, 'order_debt': orders['debt'], 'order_revenue': orders['revenue'], 'total': total, 'completed': completed, 'cancelled': cancelled,
        'average': completed_value / completed if completed else 0,
        'cancel_rate': cancelled * 100 / total if total else 0,
        'new': new, 'returning': len(visitors) - new, 'bars': bars,
        'services': done.values('service__name').annotate(count=Count('pk'), revenue=Sum('price')).order_by('-count', 'service__name'),
        'staff': done.values('staff__name', 'staff_id').annotate(count=Count('pk'), revenue=Sum('price')).order_by('-revenue', 'staff__name'),
    }
