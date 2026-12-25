import re
from datetime import datetime, time, timedelta
from decimal import Decimal
from collections import defaultdict
from django.utils import timezone
from .models import Booking, BookingPayment, Staff, GroupSession, FieldVisit
from .availability import working_intervals
from .ai_bookings import parse_day


def period_bounds(args):
    today=timezone.localdate(); p=args.get('period','today'); start=end=today
    if p=='yesterday': start=end=today-timedelta(days=1)
    elif p=='tomorrow': start=end=today+timedelta(days=1)
    elif p=='week': start=today-timedelta(days=today.weekday()); end=start+timedelta(days=6)
    elif p=='month': start=today.replace(day=1); end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1)
    elif p=='custom': start=parse_day(args['start']); end=parse_day(args['end'])
    elif p!='today': raise ValueError('Уточните период.')
    if not 0 <= (end-start).days <= 365: raise ValueError('Период не более года.')
    return start,end


def union_minutes(intervals):
    merged=[]
    for a,b in sorted(intervals):
        if a>=b: continue
        if merged and a<=merged[-1][1]: merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else: merged.append((a,b))
    return sum((b-a).total_seconds()/60 for a,b in merged)


def report(b,args):
    from .ai_tools import spec
    spec(b,'bookings')
    start,end=period_bounds(args)
    mode=args.get('mode','staff')
    if mode not in ('staff','services','days'): raise ValueError('Неизвестный вид отчёта.')
    lo=timezone.make_aware(datetime.combine(start,time.min)); hi=timezone.make_aware(datetime.combine(end+timedelta(days=1),time.min))
    base=Booking.objects.filter(business=b)
    if args.get('staff_id'): base=base.filter(staff_id=args['staff_id'])
    bookings=list(base.filter(start__gte=lo,start__lt=hi).select_related('staff','service'))
    payments=BookingPayment.objects.filter(booking__in=base,day__range=(start,end)).select_related('booking__staff','booking__service')
    def key(o):
        if mode=='staff': return o.staff.name if o.staff_id else 'Без сотрудника'
        if mode=='services': return o.display_service or 'Без услуги'
        return str(timezone.localtime(o.start).date())
    def fresh(): return dict(total=0,done=0,planned=0,cancelled=0,completed_value=Decimal(0),revenue=Decimal(0))
    stats=defaultdict(fresh)
    for o in bookings:
        r=stats[key(o)]; r['total']+=1; r[o.status]+=1
        if o.status=='done': r['completed_value']+=o.price
    for p in payments:
        k=str(p.day) if mode=='days' else key(p.booking); stats[k]['revenue']+=p.amount
    days=[start+timedelta(days=i) for i in range((end-start).days+1)]
    if mode=='days':
        for d in days: stats[str(d)]
    if mode=='staff':
        staff=Staff.objects.filter(business=b,active=True)
        if args.get('staff_id'): staff=staff.filter(pk=args['staff_id'])
        busy=list(Booking.objects.filter(business=b,start__lt=hi,end__gt=lo).exclude(status='cancelled').values_list('staff_id','start','end'))
        groups=list(GroupSession.objects.filter(business=b,start__lt=hi,end__gt=lo).exclude(status='cancelled').values_list('trainer_id','start','end'))
        visits=list(FieldVisit.objects.filter(business=b,start__lt=hi,end__gt=lo).exclude(status='cancelled').values_list('staff_id','start','end'))
        for s in staff:
            work=occupied=0
            spans=[(a,z) for sid,a,z in busy if sid in (None,s.pk)]+[(a,z) for sid,a,z in groups+visits if sid==s.pk]
            for d in days:
                for a,z in working_intervals(s,d):
                    work+=max(0,(z-a).total_seconds()/60)
                    occupied+=union_minutes([(max(a,x),min(z,y)) for x,y in spans if x<z and y>a])
            stats[s.name].update(work_hours=round(work/60,2),busy_hours=round(occupied/60,2),free_hours=round((work-occupied)/60,2),load=round(100*occupied/work,1) if work else None)
    rows=[]
    for name,r in stats.items():
        rows.append(dict(title=name,**{k:str(v) if isinstance(v,Decimal) else v for k,v in r.items()}))
    metric=args.get('sort','done')
    rows.sort(key=lambda r:r['title'] if mode=='days' else (-Decimal(str(r.get(metric) or 0)),-r['done'],r['title']))
    return {'start':str(start),'end':str(end),'count':len(rows),'rows':rows,'mode':mode,'sort':metric}


def request_args(text):
    # Only explicit read requests; never intercept mutation commands.
    if not re.match(r'^(покажи|покажите|выведи|какая|какой|какие|сколько|кто|сравни|сформируй|рейтинг|аналитика)',text): return None
    if re.search(r'\b(создай|удали|отмени|измени|запиши|оплати|перенеси|установи|назначь)\b',text): return None
    staff=bool(re.search(r'сотрудник|мастер',text))
    ranking=bool(re.search(r'рейтинг|популярн|больше всего|сравни|эффективност',text))
    if staff and (ranking or 'загрузк' in text or 'выручк' in text): mode='staff'
    elif ranking and 'услуг' in text: mode='services'
    elif 'график выручки' in text: mode='days'
    elif 'аналитик' in text and 'расписани' in text: mode='staff'
    else: return None
    # Named or filtered staff requests must not silently become global reports.
    if re.search(r'тест-|\b(?:сотрудника|мастера)\s+(?!на\b|за\b|с\b|по\b|в\b|и\b)',text): return None
    args={'mode':mode,'sort':'revenue' if 'выручк' in text and ranking else 'load' if 'загрузк' in text else 'done'}
    dates=re.findall(r'(?<!\d)(?:\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})(?!\d)',text)
    if dates:
        if len(dates)>2: raise ValueError('Уточните диапазон дат.')
        def iso(d): return datetime.strptime(d,'%d.%m.%Y' if '.' in d else '%Y-%m-%d').date().isoformat()
        args.update(period='custom',start=iso(dates[0]),end=iso(dates[-1]))
    elif 'завтра' in text: args['period']='tomorrow'
    elif 'вчера' in text: args['period']='yesterday'
    elif re.search(r'недел',text): args['period']='week'
    elif re.search(r'месяц',text): args['period']='month'
    elif 'сегодня' in text: args['period']='today'
    else: return None
    if re.search(r'прошл|следующ|последн',text): return None
    return args
