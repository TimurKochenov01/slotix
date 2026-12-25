import re
from difflib import SequenceMatcher
from datetime import date
from decimal import Decimal
from collections import defaultdict
from django.utils import timezone
from django.db.models import F


def normalize(s):
    return ' '.join(re.findall(r'\w+', str(s).casefold().replace('ё','е')))


def score(a,b):
    a,b=normalize(a),normalize(b)
    if not a or not b: return 0
    if a==b: return 1
    if a in b.split(): return .95
    x,y=a.split(),b.split()
    if len(x)!=len(y): return 0
    ratios=[SequenceMatcher(None,i,j).ratio() for i,j in zip(x,y)]
    return sum(ratios)/len(ratios) if min(ratios)>=.75 else 0


def search_orders(b,args):
    from .adaptive import contact
    show=contact(b,'workorders')
    if not show and (args.get('client') or args.get('client_id') or args.get('mode')=='ranking'):return 'Поле клиента отключено в заказах.'
    qs=b.workorders.select_related('client').exclude(status='cancelled')
    name=str(args.get('client') or '').strip()
    if args.get('client_id') is not None:
        c=b.clients.filter(pk=args['client_id']).first()
        if not c: return 'Клиент не найден в этой CRM.'
        qs=qs.filter(client_id=c.pk)
    elif name:
        names=set(qs.values_list('client_name',flat=True)) | set(qs.values_list('client__name',flat=True)) | set(b.clients.values_list('name',flat=True))
        ranked=sorted(((score(name,n),n) for n in names if n),reverse=True)
        if not ranked or ranked[0][0]<.84: return f'Не нашёл клиента «{name}» в этой CRM. Уточните имя.'
        exact={normalize(n) for _,n in ranked if normalize(n)==normalize(name)}
        best=ranked[0][0]
        matches=exact or {normalize(n) for s,n in ranked if s>=.84 and best-s<.035}
        if len(matches)>1:
            options=sorted({n for _,n in ranked if normalize(n) in matches})
            return 'Уточните клиента: '+', '.join(options)
        clients=[c for c in b.clients.all() if normalize(c.name) in matches]
        if len(clients)>1:
            return 'Найдено несколько клиентов с одинаковым именем. Уточните клиента по номеру: '+', '.join(f'#{c.pk} {c.name}' for c in clients)
        client_ids={c.pk for c in clients}
        ids=[o.pk for o in qs if o.client_id in client_ids or normalize(o.display_client) in matches or (not o.client_id and normalize(o.client_name) in matches)]
        qs=qs.filter(pk__in=ids)
    status=args.get('status','all'); payment=args.get('payment','all')
    if status=='done': qs=qs.filter(status='done')
    elif status=='active': qs=qs.exclude(status='done')
    elif status!='all': raise ValueError('Неизвестный статус заказа.')
    if payment=='paid': qs=qs.filter(paid__gte=F('price'))
    elif payment=='partial': qs=qs.filter(paid__gt=0,paid__lt=F('price'))
    elif payment=='unpaid': qs=qs.filter(paid=0,price__gt=0)
    elif payment=='debt': qs=qs.filter(paid__lt=F('price'))
    elif payment!='all': raise ValueError('Неизвестный фильтр оплаты.')
    start=args.get('start'); end=args.get('end')
    if start: qs=qs.filter(day__gte=date.fromisoformat(start))
    if end: qs=qs.filter(day__lte=date.fromisoformat(end))
    if start and end and start>end: raise ValueError('Начало периода позже окончания.')
    rows=list(qs.order_by('-day','-pk')); zero=Decimal('0')
    if not rows: return 'По указанным условиям заказов не найдено.'
    total=sum((o.price for o in rows),zero); paid=sum((o.paid for o in rows),zero); debt=sum((max(zero,o.price-o.paid) for o in rows),zero)
    summary=f'Заказов: {len(rows)}. Стоимость: {total:.2f} ₽. Оплачено: {paid:.2f} ₽. Долг: {debt:.2f} ₽.'
    mode=args.get('mode','list')
    if mode=='totals': return summary+' Суммы по заказам, не по датам платежей.'
    if mode=='ranking':
        groups=defaultdict(lambda: zero)
        for o in rows: groups[o.display_client or 'Без клиента']+=o.paid
        return summary+'\nПо оплатам:\n'+'\n'.join(f'{n}: {v:.2f} ₽' for n,v in sorted(groups.items(),key=lambda x:x[1],reverse=True)[:20])
    return summary+'\n'+'\n'.join(f'#{o.pk} {o.day:%d.%m.%Y} — {o.title}{(", "+o.display_client) if show and o.display_client else ""}: {o.price} ₽, оплачено {o.paid} ₽, {o.get_status_display()}' for o in rows[:30])+ ('\nПоказаны первые 30 заказов; итоги по всем найденным.' if len(rows)>30 else '')
