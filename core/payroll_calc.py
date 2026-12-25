from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Sum, Q
from .models import Booking, GroupSession, GroupParticipant, RepairOrder, FieldVisit, WorkOrder

ZERO = Decimal('0')

def work_summary(business, staff, month):
    scope = dict(business=business, staff=staff, status='done')
    period = lambda field: {field+'__year': month.year, field+'__month': month.month}
    bookings = Booking.objects.filter(**scope, **period('start'))
    sessions = GroupSession.objects.filter(business=business, trainer=staff, status='done', **period('start'))
    repairs = RepairOrder.objects.filter(**scope, **period('completed_on'))
    visits = FieldVisit.objects.filter(**scope, **period('completed_at'))
    orders = WorkOrder.objects.filter(**scope).filter(Q(**period('completed_on')) | Q(completed_on__isnull=True, **period('day')))
    def total(qs, field):
        return qs.aggregate(total=Sum(field))['total'] or ZERO
    participants=GroupParticipant.objects.filter(session__in=sessions,status='done')
    group_value=total(participants.filter(subscription__isnull=True),'price')+sum((p.subscription.visit_value for p in participants.filter(subscription__isnull=False,attendance__isnull=False).select_related('subscription')),ZERO)
    return [
        ('Услуги', bookings.count(), total(bookings,'price')),
        ('Групповые занятия', sessions.count(), group_value),
        ('Ремонты', repairs.count(), total(repairs,'labor')),
        ('Выезды', visits.count(), total(visits,'price')),
        ('Заказы', orders.count(), total(orders,'price')),
    ]

def calculated_amount(business, staff, month, kind, rate):
    if kind == 'fixed': return rate
    rows = work_summary(business, staff, month)
    if kind=='services':return (rows[0][2]*rate/100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    base = sum((r[2] for r in rows), ZERO) if kind == 'percent' else sum(r[1] for r in rows)
    return (base * rate / (100 if kind == 'percent' else 1)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
