import re
from datetime import timedelta
from decimal import Decimal
from django.db.models import Sum, Q
from django.utils import timezone
from .models import Booking, BookingPayment

def words(value):
    return re.findall(r'[а-яёa-z0-9]+',str(value).casefold().replace('ё','е'))


def matches(value, query):
    def stem(w):
        return re.sub(r'(ого|ему|ому|ыми|ими|ая|ый|ий|ой|ую|юю|ом|ем|а|я|у|ю|ы|и|е|о)$','',w) if len(w)>4 else w
    target=words(value); terms=words(query)
    return bool(terms) and all(any(t==v or stem(t)==stem(v) for v in target) for t in terms)


def report(b, action, args):
    from .ai_tools import spec
    spec(b, 'bookings')
    q=Booking.objects.filter(business=b)
    if action=='booking_payment_history':
        if args.get('id'): q=q.filter(pk=args['id'])
        if args.get('search') or args.get('service'):
            ids=[o.pk for o in q.select_related('client','service').iterator() if (not args.get('search') or matches(o.display_client,args['search'])) and (not args.get('service') or matches(o.display_service,args['service']))]
            q=q.filter(pk__in=ids)
        if not (args.get('id') or args.get('search')): raise ValueError('Уточните клиента или запись.')
        payments=BookingPayment.objects.filter(booking__in=q).select_related('booking__client','booking__service').order_by('day','pk')
        if args.get('start'): payments=payments.filter(day__gte=str(args['start'])[:10])
        if args.get('end'): payments=payments.filter(day__lte=str(args['end'])[:10])
        return {'count':payments.count(),'rows':[{'title':p.booking.display_client,'service':p.booking.display_service,'day':str(p.day),'amount':str(p.amount),'method':p.get_method_display()} for p in payments[:50]],'paid':str(payments.aggregate(s=Sum('amount'))['s'] or 0)}
    from .ai_bookings import parse_day
    today=timezone.localdate(); period=args.get('period','today')
    start,end=today,today
    if period=='tomorrow': start=end=today+timedelta(days=1)
    elif period=='week': start=today-timedelta(days=today.weekday()); end=start+timedelta(days=6)
    elif period=='month': start=today.replace(day=1); end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1)
    elif period=='custom': start=parse_day(args['start']); end=parse_day(args['end'])
    elif period!='today': raise ValueError('Уточните период.')
    if not 0 <= (end-start).days <=365: raise ValueError('Некорректный период.')
    payments=BookingPayment.objects.filter(booking__in=q,day__range=(start,end))
    planned=q.filter(status='planned',start__date__range=(start,end))
    if args.get('future'): planned=q.filter(status='planned',start__gte=timezone.now())
    debt=sum((max(Decimal(0),o.price-sum((p.amount for p in o.payments.all()),Decimal(0))) for o in q.filter(status='done').prefetch_related('payments')),Decimal(0))
    return {'start':str(start),'end':str(end),'revenue':str(payments.aggregate(s=Sum('amount'))['s'] or 0),'debt':str(debt),'expected':str(sum(max(Decimal(0),o.price-sum(p.amount for p in o.payments.all())) for o in planned.prefetch_related('payments'))),'forecast_scope':'Все будущие записи' if args.get('future') else 'Выбранный период'}
