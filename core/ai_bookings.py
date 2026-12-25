from datetime import date, datetime, timedelta
from django.db.models import Q
from django.utils import timezone
from . import models as m
from .bookings import BookingForm
from .availability import free_slots
from .materials import sync
from .notifications import enqueue

ACTIONS={'booking_pay','booking_list','booking_slots','booking_create','booking_update','staff_services','staff_schedule_get','staff_schedule_set'}

def parse_day(value):
    value=str(value)
    try:
        return date.fromisoformat(value)
    except ValueError:
        dt=datetime.fromisoformat(value)
        return timezone.localtime(dt).date() if timezone.is_aware(dt) else dt.date()

def execute(b, action, a):
    from .ai_tools import spec, obj, enabled
    if action in ('staff_schedule_get','staff_schedule_set'):
        from .modules import feature_enabled
        from .bookings import StaffScheduleForm
        p=obj(b,'staff',a['staff_id'])
        if not feature_enabled(b,'staff','schedules'): raise ValueError('Включите графики сотрудников в настройках CRM.')
        if action=='staff_schedule_set':
            if not b.access_active: raise ValueError('Подписка неактивна.')
            days=a.get('weekdays'); changes=a.get('values')
            allowed={'is_working','start_time','end_time','break_start','break_end'}
            if not isinstance(days,list) or not days or any(type(d) is not int or d not in range(7) for d in days) or not isinstance(changes,dict) or not changes or set(changes)-allowed: raise ValueError('Некорректные параметры графика.')
            if 'is_working' in changes and type(changes['is_working']) is not bool: raise ValueError('Некорректный рабочий день.')
            forms=[]
            for d in sorted(set(days)):
                row=m.StaffSchedule.objects.filter(staff=p,weekday=d).first() or m.StaffSchedule(staff=p,weekday=d,is_working=d<5)
                data={k:getattr(row,k) for k in allowed}; data.update(changes)
                form=StaffScheduleForm(data,instance=row)
                if not form.is_valid(): raise ValueError('; '.join(str(e) for errors in form.errors.values() for e in errors))
                forms.append(form)
            for form in forms: form.save()
        rows={r.weekday:r for r in m.StaffSchedule.objects.filter(staff=p)}
        return {'staff':p.name,'rows':[{'weekday':label,'is_working':bool(rows.get(d) and rows[d].is_working),'start':str(rows[d].start_time) if d in rows else '', 'end':str(rows[d].end_time) if d in rows else '', 'break_start':str(rows[d].break_start or '') if d in rows else '', 'break_end':str(rows[d].break_end or '') if d in rows else ''} for d,label in m.StaffSchedule.WEEKDAYS]}
    spec(b,'bookings')
    q=m.Booking.objects.filter(business=b)
    result=booking_result
    if action=='booking_pay':
        from .booking_payments import accept
        return result(accept(b,a['id'],a['amount'],a['method']))
    if action=='booking_list':
        if not a.get('id') or a.get('start') or a.get('end'):
            start=parse_day(a.get('start') or a.get('end') or timezone.localdate())
            end=parse_day(a.get('end') or start)
            if not 0 <= (end-start).days <= 365: raise ValueError('Некорректный период.')
            q=q.filter(start__date__range=(start,end))
        for k in ('client_id','staff_id','service_id','status','id'):
            if k in a: q=q.filter(**{k:a[k]})
        if a.get('search'): q=q.filter(Q(client__name__icontains=a['search'])|Q(client_name__icontains=a['search']))
        return {'count':q.count(),'rows':[result(o) for o in q.select_related('client','service','staff')[:50]]}
    if action=='booking_slots':
        spec(b,'staff'); s=obj(b,'services',a['service_id']); day=parse_day(a['day'])
        if not s.active: raise ValueError('Услуга неактивна.')
        if not 0 <= (day-timezone.localdate()).days <= 365: raise ValueError('Выберите будущую дату до года.')
        staff=m.Staff.objects.filter(business=b,active=True,services=s)
        if a.get('staff_id'): staff=staff.filter(pk=a['staff_id'])
        return {'rows':[{'id':p.pk,'staff':p.name,'service':s.name,'duration':s.duration,'price':str(s.price),'slots':free_slots(p,day,s.duration)} for p in staff[:50]]}
    if not b.access_active: raise ValueError('Подписка неактивна.')
    if action=='staff_services':
        p=obj(b,'staff',a['staff_id']); ids=a['service_ids']
        if not isinstance(ids,list) or len(ids)>100: raise ValueError('Некорректный список услуг.')
        services=[obj(b,'services',i) for i in ids]; p.services.set(services)
        return {'id':p.pk,'staff':p.name,'service':', '.join(s.name for s in services)}
    o=obj(b,'bookings',a['id']) if action=='booking_update' else m.Booking(business=b)
    old_status=o.status if o.pk else None; old_service=o.service_id; old_start=o.start if o.pk else None
    if o.pk and o.payments.exists() and (set(a)-{'id','status'} or a.get('status')!='done'):
        raise ValueError('Запись с оплатой можно только завершить.')
    if old_status=='done' and set(a)-{'id','status'}: raise ValueError('Завершённую запись нельзя редактировать через AI.')
    if old_status=='done' and a.get('status')!='done': raise ValueError('Изменение завершённой записи доступно через интерфейс CRM.')
    if set(a)-{'id','client_id','client_name','service_id','staff_id','start','status','price','duration','service_name'}: raise ValueError('Недоступные поля записи.')
    if a.get('status')=='cancelled' and o.pk:
        if o.payments.exists(): raise ValueError('Запись с оплатой нельзя отменить.')
        o.status='cancelled'; o.save(update_fields=['status']); sync(o,old_status,old_service)
        if old_status!='cancelled': enqueue(o,'cancelled')
        return result(o)
    if not o.pk and a.get('status','planned')!='planned': raise ValueError('Создавайте сначала плановую запись.')
    client=obj(b,'clients',a['client_id']) if a.get('client_id') else (o.client if o.pk else None)
    service=obj(b,'services',a['service_id']) if a.get('service_id') else (o.service if o.pk else None)
    staff=obj(b,'staff',a['staff_id']) if a.get('staff_id') else (o.staff if o.pk else None)
    start=a.get('start',timezone.localtime(o.start).strftime('%Y-%m-%dT%H:%M') if o.pk else '')
    name=client.name if client else a.get('client_name',o.client_name)
    data={'client':client.pk if client else '', 'new_client_name':name,'new_client_phone':client.phone if client else o.client_phone,'service':service.pk if service else '', 'staff':staff.pk if staff else '', 'start':start,'status':a.get('status',o.status),'manual_service':a.get('service_name',o.service_name),'manual_duration':a.get('duration',o.duration),'manual_price':a.get('price',o.price)}
    form=BookingForm(data,business=b,instance=o)
    if not form.is_valid(): raise ValueError('; '.join(str(e) for errors in form.errors.values() for e in errors))
    d=form.cleaned_data; o=form.save(commit=False); o.business=b
    if form.services_on:o.service=d.get('service')
    if form.staff_on:o.staff=d.get('staff')
    if form.clients_on:o.client=d.get('client')
    if not form.contact and (a.get('client_id') or a.get('client_name')):raise ValueError('Поле клиента отключено.')
    if form.clients_on and name and not o.client:
        matches=list(m.Client.objects.filter(business=b,name__iexact=name)[:2])
        if len(matches)>1: raise ValueError('Уточните ID клиента.')
        o.client=matches[0] if matches else m.Client.objects.create(business=b,name=name)
    if form.contact:o.client_name=name; o.client_phone=o.client.phone if o.client_id else data['new_client_phone']
    o.service_name=o.service.name if o.service_id else d['manual_service']
    if not o.service_id: o.duration,o.price=d['manual_duration'],d['manual_price']
    elif old_service!=o.service_id: o.duration,o.price=o.service.duration,o.service.price
    if 'price' in a: o.price=a['price']
    if o.service_id and 'duration' in a: raise ValueError('Длительность определяется услугой.')
    o.end=o.start+timedelta(minutes=o.duration); o.full_clean(); o.save(); sync(o,old_status,old_service)
    if old_status and o.status=='planned' and (old_start!=o.start or old_service!=o.service_id or old_status!=o.status): enqueue(o,'changed')
    return result(o)

def booking_result(o):
    from .booking_payments import paid
    received=paid(o)
    row={'paid':str(received),'debt':str(max(o.price-received,0) if o.status=='done' else 0),'id':o.pk,'client':o.display_client,'service':o.display_service,'staff':o.staff.name if o.staff_id else '', 'start':timezone.localtime(o.start).isoformat(),'end':timezone.localtime(o.end).isoformat(),'status':o.get_status_display(),'price':str(o.price),'duration':o.duration}

    from .adaptive import contact,enabled
    if not contact(o.business,'bookings'):row.pop('client')
    if not enabled(o.business,'staff'):row.pop('staff')
    return row

def filter_bookings(q, filters, search=None):
    aliases={'client':'client_name','staff':'staff_name','service':'service_name','date':'day','start_date':'day','start__date':'day'}
    for key,value in filters.items():
        key=aliases.get(key,key)
        if key=='client_name': q=q.filter(Q(client__name__icontains=value)|Q(client_name__icontains=value))
        elif key=='staff_name': q=q.filter(staff__name__icontains=value)
        elif key=='service_name': q=q.filter(Q(service__name__icontains=value)|Q(service_name__icontains=value))
        elif key=='day': q=q.filter(start__date=parse_day(value))
        elif key in ('id','client_id','staff_id','service_id','status','price','start','end'): q=q.filter(**{key:value})
        else: raise ValueError('Недоступный фильтр записи: '+key)
    if search: q=q.filter(Q(client__name__icontains=search)|Q(client_name__icontains=search))
    return q
