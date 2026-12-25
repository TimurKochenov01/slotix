"""Current single-customer balances, using source records rather than copies."""
from decimal import Decimal
from .models import (Booking, WorkOrder, GroupParticipant, ClientPass, RepairOrder,
                     FieldVisit, RentalSession, RetailReceipt, RetailSale, GiftCertificate)
from .group_payments import paid as group_paid
ZERO=Decimal(0)

def account_rows(business, client):
    rows=[]
    def add(kind,title,day,price,received,href,completed=True):
        price=Decimal(price); received=Decimal(received)
        rows.append(dict(kind=kind,title=title,day=day,price=price,paid=received,
                         debt=max(ZERO,price-received),href=href,completed=completed))
    from django.utils import timezone
    for obj in Booking.objects.filter(business=business,client=client).exclude(status='cancelled').prefetch_related('payments'):
        add('Услуги',obj.display_service,timezone.localtime(obj.start).date(),obj.price,sum((p.amount for p in obj.payments.all()),ZERO),'/#bookings',obj.status=='done')
    for obj in WorkOrder.objects.filter(business=business,client=client).exclude(status='cancelled'):
        add('Заказы',obj.title,obj.day,obj.price,obj.paid,'/orders/',obj.status=='done')
    for obj in GroupParticipant.objects.filter(session__business=business,client=client).exclude(status='cancelled').select_related('session'):
        if obj.session.status=='cancelled' or obj.subscription_id: continue
        add('Группы',obj.session.name,timezone.localtime(obj.session.start).date(),obj.price,group_paid(obj),'/groups/',obj.status=='done')
    for obj in ClientPass.objects.filter(business=business,client=client).prefetch_related('payments'):
        add('Абонементы',obj.name,obj.day,obj.price,sum((p.amount for p in obj.payments.all()),ZERO),'/section/passes/')
    for obj in RepairOrder.objects.filter(business=business,vehicle__client=client).exclude(status='cancelled').prefetch_related('parts','payments'):
        add('Ремонты',obj.title,obj.day,obj.total,obj.paid,'/repair-orders/',obj.status=='done')
    for obj in FieldVisit.objects.filter(business=business,client=client).exclude(status='cancelled').prefetch_related('payments'):
        add('Выезды',obj.name,timezone.localtime(obj.start).date(),obj.total,sum((p.amount for p in obj.payments.all()),ZERO),'/visits/',obj.status=='done')
    for obj in RentalSession.objects.filter(business=business,client=client,ended__isnull=False).select_related('room').prefetch_related('payments'):
        add('Аренда',obj.room.name,timezone.localtime(obj.ended).date(),obj.amount,sum((p.amount for p in obj.payments.all()),ZERO),'/rentals/')
    for obj in RetailReceipt.objects.filter(business=business,client=client,returned_on__isnull=True).prefetch_related('payments','lines'):
        add('Продажи',f'Чек №{obj.pk}',obj.day,obj.total,obj.paid,'/rentals/' if obj.rental_id else '/section/sales/')
    for obj in RetailSale.objects.filter(business=business,client=client,receipt__isnull=True,returned=False).select_related('product'):
        add('Продажи',obj.product.name,obj.day,obj.total,obj.total,'/section/sales/')
    for obj in GiftCertificate.objects.filter(business=business,client=client):
        add('Сертификаты',obj.code,obj.day,obj.nominal,obj.nominal,'/loyalty/')
    return sorted(rows,key=lambda r:r['day'],reverse=True)

def balances(business,client):
    rows=account_rows(business,client)
    return dict(account_rows=rows,account_paid=sum((r['paid'] for r in rows),ZERO),
                account_debt=sum((r['debt'] for r in rows if r['completed']),ZERO),
                account_expected=sum((r['debt'] for r in rows if not r['completed']),ZERO))

def outstanding_totals(business, clients):
    """Find open balances in batches instead of querying every client's ledger."""
    from django.db.models import F, Sum
    from collections import defaultdict
    from django.db import connection
    if business is None:
        return {}
    scope=clients.values('pk')
    result=defaultdict(lambda:[ZERO,ZERO])
    def add(pk,amount,completed):
        if amount>0:result[pk][0 if completed else 1]+=amount
    for row in WorkOrder.objects.filter(business=business,client_id__in=scope,price__gt=F('paid')).exclude(status='cancelled').values('client_id','status').annotate(balance=Sum(F('price')-F('paid'))):
        add(row['client_id'],row['balance'].quantize(Decimal('.01')),row['status']=='done')
    def scan(qs, owner, price, received, completed=lambda o:True):
        for obj in qs.iterator(chunk_size=500):
            add(owner(obj),price(obj)-received(obj),completed(obj))
    def received(obj):return sum((p.amount for p in obj.payments.all()),ZERO)
    scan(Booking.objects.filter(business=business,client_id__in=scope).exclude(status='cancelled').prefetch_related('payments'),lambda o:o.client_id,lambda o:o.price,received,lambda o:o.status=='done')
    scan(ClientPass.objects.filter(business=business,client_id__in=scope).prefetch_related('payments'),lambda o:o.client_id,lambda o:o.price,received)
    scan(RepairOrder.objects.filter(business=business,vehicle__client_id__in=scope).exclude(status='cancelled').select_related('vehicle').prefetch_related('parts','payments'),lambda o:o.vehicle.client_id,lambda o:o.total,lambda o:o.paid,lambda o:o.status=='done')
    scan(FieldVisit.objects.filter(business=business,client_id__in=scope).exclude(status='cancelled').prefetch_related('payments'),lambda o:o.client_id,lambda o:o.total,received,lambda o:o.status=='done')
    scan(RentalSession.objects.filter(business=business,client_id__in=scope,ended__isnull=False).prefetch_related('payments'),lambda o:o.client_id,lambda o:o.amount,received)
    scan(RetailReceipt.objects.filter(business=business,client_id__in=scope,returned_on__isnull=True).prefetch_related('payments','lines'),lambda o:o.client_id,lambda o:o.total,lambda o:o.paid)
    # Group payments use a legacy standalone table. Read their amounts once.
    totals={}
    with connection.cursor() as c:
        c.execute('SELECT g.participant_id,g.amount FROM core_group_payment g JOIN core_groupparticipant p ON g.participant_id=p.id JOIN core_groupsession s ON p.session_id=s.id WHERE s.business_id=%s',[business.pk])
        for pk,amount in c.fetchall(): totals[pk]=totals.get(pk,ZERO)+Decimal(str(amount))
    groups=GroupParticipant.objects.filter(session__business=business,client_id__in=scope,subscription__isnull=True).exclude(status='cancelled').exclude(session__status='cancelled')
    for p in groups.iterator():
        add(p.client_id,p.price-totals.get(p.pk,p.price if p.paid_at else ZERO),p.status=='done')
    return dict(result)

def outstanding_client_ids(business, clients):
    return outstanding_totals(business,clients).keys()

