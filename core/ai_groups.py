from datetime import datetime, timedelta
from decimal import Decimal
from django.db import transaction
from django.db.models import Q,F
from django.utils import timezone
from . import models as m
from .modules import module_rows, core_enabled
from .ai_schedule_reports import period_bounds
from .group_payments import paid, pay, history


def get(q,pk):
    obj=q.filter(pk=pk).first()
    if obj is None: raise ValueError('Запись не найдена в этом бизнесе.')
    return obj

def dt(value):
    d=datetime.fromisoformat(value)
    return timezone.make_aware(d) if timezone.is_naive(d) else d

def row(s):
    ps=list(s.participants.all())
    return dict(id=s.pk,name=s.name,staff=s.trainer.name,start=timezone.localtime(s.start).isoformat(),end=timezone.localtime(s.end).isoformat(),capacity=s.capacity,price=str(s.price),status=s.get_status_display(),participants=len(ps),free_places=max(0,s.capacity-sum(p.status != "cancelled" for p in ps)) if s.status=='planned' else 0,done=sum(p.status=='done' for p in ps),revenue=str(sum((paid(p) for p in ps),Decimal(0))))

def conflicts(b,s):
    from .resource_schedule import validate_group
    validate_group(s)

@transaction.atomic
def execute(b,action,a):
    enabled={r['key'] for r in module_rows(b) if r['selected']}
    if 'groups' not in enabled: raise ValueError('Включите групповые занятия в настройках.')
    q=m.GroupSession.objects.filter(business=b)
    if action=='group_payment_history':
        from .ai_group_history import payment_history
        return payment_history(b,a)
    if action=='group_list':
        if a.get('id'): q=q.filter(pk=a['id'])
        if a.get('search'): q=q.filter(name__icontains=a['search'])
        if a.get('period') or a.get('start'):
            lo,hi=period_bounds(a); q=q.filter(start__date__range=(lo,hi))
        return {'count':q.count(),'rows':[row(s) for s in q.select_related('trainer').prefetch_related('participants').order_by('start')[:50]]}
    if action=='group_participants':
        s=get(q,a['id']); ps=s.participants.select_related('client'); return {**row(s),'count':ps.count(),'rows':[dict(id=p.pk,client=p.client.name,status=p.get_status_display(),price=str(p.price),paid=str(paid(p)),debt=str(p.price-paid(p)),day=str(timezone.localtime(p.paid_at).date()) if p.paid_at else None) for p in ps[:50]]}
    if action=='group_report':
        lo,hi=period_bounds(a); sessions=q.filter(start__date__range=(lo,hi)); ps=m.GroupParticipant.objects.filter(session__in=sessions); payments=m.GroupParticipant.objects.filter(session__business=b); return dict(start=str(lo),end=str(hi),total=sessions.count(),done=sessions.filter(status='done').count(),cancelled=sessions.filter(status='cancelled').count(),participants=ps.count(),attended=ps.filter(status='done').count(),revenue=str(sum((Decimal(r['amount']) for p in payments for r in history(p) if str(lo)<=r['day']<=str(hi)),Decimal(0))))
    m.Business.objects.filter(pk=b.pk).update(name=F("name"))
    b=m.Business.objects.select_for_update().get(pk=b.pk)
    if not b.access_active or 'staff' not in enabled or not core_enabled(b,'clients'): raise ValueError('Изменения недоступны.')
    if action=='group_create':
        s=m.GroupSession(business=b,name=a['name'],trainer=get(m.Staff.objects.filter(business=b,active=True),a['staff_id']),start=dt(a['start']),end=dt(a['end']),capacity=a['capacity'],price=Decimal(str(a['price'])))
        if a.get('room_id'):
            if 'rooms' not in enabled: raise ValueError('Включите помещения.')
            s.room=get(m.Room.objects.filter(business=b),a['room_id'])
        if a.get('staff_name') and s.trainer.name.casefold()!=a['staff_name'].casefold(): raise ValueError('Имя тренера изменилось. Повторите команду.')
        s.full_clean(); conflicts(b,s); s.save(); return row(s)
    s=get(q.select_for_update(),a['id'])
    if action=='group_pay':
        p=get(s.participants.select_for_update(),a['participant_id'])
        total=pay(p,a.get('amount'),a.get('method','unknown'),a.get('token'),a.get('expected'))
        return dict(client=p.client.name,name=s.name,price=str(p.price),paid=str(total),debt=str(p.price-total),status=p.get_status_display(),free_places=row(s)['free_places'])
    if s.status!='planned': raise ValueError('Занятие закрыто.')
    if action=='group_move':
        if s.participants.exclude(status='planned').exists(): raise ValueError('Посещаемость уже отмечена.')
        duration=s.end-s.start; s.start=dt(a['start']); s.end=dt(a['end']) if a.get('end') else s.start+duration; conflicts(b,s); s.save(update_fields=['start','end'])
    elif action=='group_join':
        if not a.get('client_id'): raise ValueError('Не указан клиент.')
        c=get(m.Client.objects.filter(business=b),a['client_id'])
        if s.participants.filter(client=c).exists(): raise ValueError('Клиент уже записан.')
        if s.participants.exclude(status="cancelled").count()>=s.capacity: raise ValueError('Нет свободных мест.')
        sub=None
        if a.get('subscription_id'):
            if 'passes' not in enabled: raise ValueError('Включите абонементы.')
            sub=get(m.ClientPass.objects.filter(business=b,client=c,frozen=False,remaining__gt=0),a['subscription_id'])
            if sub.expiry and sub.expiry<timezone.localtime(s.start).date(): raise ValueError('Абонемент недоступен.')
        m.GroupParticipant.objects.create(session=s,client=c,subscription=sub,price=0 if sub else s.price)
    elif action in ('group_attend','group_absent','group_remove'):
        p=get(s.participants.select_for_update(),a['participant_id'])
        if p.status!='planned': raise ValueError('Посещаемость уже отмечена.')
        if action in ('group_remove','group_absent') and paid(p): raise ValueError('Сначала оформите возврат оплаты.')
        if action=='group_remove':
            if history(p): raise ValueError('Сохраните историю платежей: отметьте неявку вместо удаления.')
            p.delete()
        elif action=='group_absent': p.status='cancelled'; p.save(update_fields=['status'])
        else:
            if s.start>timezone.now(): raise ValueError('Занятие ещё не началось.')
            if p.subscription_id:
                if 'passes' not in enabled: raise ValueError('Включите абонементы.')
                sub=get(m.ClientPass.objects.select_for_update().filter(business=b,client=p.client,frozen=False,remaining__gt=0),p.subscription_id)
                if sub.expiry and sub.expiry<timezone.localtime(s.start).date(): raise ValueError('Абонемент недоступен.')
                m.ClientPass.objects.filter(pk=sub.pk).update(remaining=F('remaining')-1); p.attendance=m.PassAttendance.objects.create(subscription=sub)
            p.status='done'; p.save(update_fields=['status','attendance'])
    elif action=='group_finish':
        if s.end>timezone.now() or s.participants.filter(status='planned').exists(): raise ValueError('Дождитесь окончания и отметьте всех участников.')
        s.status='done'; s.save(update_fields=['status'])
    elif action=='group_cancel':
        if any(paid(p) for p in s.participants.all()): raise ValueError('Есть платежи. Сначала оформите возврат.')
        if s.participants.filter(status='done').exists(): raise ValueError('Есть отмеченные посещения.')
        s.participants.update(status='cancelled'); s.status='cancelled'; s.save(update_fields=['status'])
    else: raise ValueError('Неизвестная операция.')
    return row(s)


def join_preview(b,a):
    if not a.get('id') or not a.get('client_id'): raise ValueError('Укажите занятие и клиента.')
    if not b.access_active or not core_enabled(b,'clients'): raise ValueError('Изменения недоступны.')
    if not any(r['key']=='groups' and r['selected'] for r in module_rows(b)): raise ValueError('Включите групповые занятия в настройках.')
    s=get(m.GroupSession.objects.filter(business=b),a['id'])
    c=get(m.Client.objects.filter(business=b),a['client_id'])
    if s.status!='planned': raise ValueError('Занятие закрыто.')
    if s.participants.filter(client=c).exists(): raise ValueError('Клиент уже записан.')
    free=s.capacity-s.participants.exclude(status="cancelled").count()
    if free<=0: raise ValueError('Нет свободных мест.')
    return dict(client=c.name,name=s.name,staff=s.trainer.name,start=timezone.localtime(s.start).isoformat(),end=timezone.localtime(s.end).isoformat(),price=str(s.price),free_places=free,capacity=s.capacity)
