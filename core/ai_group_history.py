"""Read-only group payment history. Session dates and payment dates are independent."""
import calendar
import re
from datetime import date, timedelta
from decimal import Decimal
from django.utils import timezone
from .models import GroupSession, Client, GroupParticipant
from .group_payments import history
from .ai_requirements import require
from .ai_payment_reports import words, matches

METHODS = {'cash': 'Наличные', 'card': 'Карта', 'transfer': 'Перевод',
           'unknown': 'Не указан'}
MONTHS = 'январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь'.split()
GENITIVE = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
MAX_ROWS = 50


def same_name(a, b):
    return len(words(a)) == len(words(b)) and matches(a, b) and matches(b, a)


def mentioned(name, text):
    """Match a whole name, including simple Russian inflections, not substrings."""
    parts = words(text)
    length = len(words(name))
    return length > 0 and any(same_name(name, ' '.join(parts[i:i+length]))
                              for i in range(len(parts)-length+1))


def iso(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError('Укажите даты в формате ГГГГ-ММ-ДД.')


def payment_history(b, args):
    allowed = {'id', 'group_name', 'client_id', 'client_name', 'session_day',
               'payment_start', 'payment_end'}
    if set(args) - allowed:
        raise ValueError('Уточните название занятия, клиента и даты платежей.')
    start = iso(args['payment_start']) if args.get('payment_start') else None
    end = iso(args['payment_end']) if args.get('payment_end') else None
    if start and end and start > end:
        raise ValueError('Начало периода позже окончания.')
    sessions = GroupSession.objects.filter(business=b)
    if args.get('id'):
        sessions = sessions.filter(pk=args['id'])
    if args.get('group_name'):
        sessions = sessions.filter(name__iexact=args['group_name'].strip())
    if args.get('session_day'):
        sessions = sessions.filter(start__date=iso(args['session_day']))
    if (args.get('id') or args.get('group_name') or args.get('session_day')) and not sessions.exists():
        raise ValueError('Занятие с указанными параметрами не найдено.')
    clients = Client.objects.filter(business=b)
    if args.get('client_id'):
        clients = clients.filter(pk=args['client_id'])
    if args.get('client_name'):
        clients = clients.filter(name__iexact=args['client_name'].strip())
    client = None
    if args.get('client_id') or args.get('client_name'):
        found = list(clients[:2])
        if len(found) != 1:
            raise ValueError('Уточните клиента: совпадений '+str(len(found))+'.')
        client = found[0]
    participants = GroupParticipant.objects.filter(session__in=sessions, client__business=b)
    if client:
        participants = participants.filter(client=client)
    participants = participants.select_related('session', 'client').order_by('session__start', 'pk')
    if client and (args.get('id') or args.get('group_name')) and not participants.exists():
        raise ValueError('Клиент не записан на указанное занятие.')
    rows = []
    all_paid = period_paid = debt = Decimal(0)
    for p in participants:
        payments = history(p)
        received = sum((Decimal(r['amount']) for r in payments), Decimal(0))
        all_paid += received
        if p.status != 'cancelled' and not p.subscription_id:
            debt += max(Decimal(0), p.price - received)
        for r in payments:
            day = iso(r['day'])
            if (start and day < start) or (end and day > end):
                continue
            period_paid += Decimal(r['amount'])
            rows.append(dict(client=p.client.name, group_name=p.session.name,
                             session_day=str(timezone.localtime(p.session.start).date()),
                             day=str(day), amount=r['amount'],
                             method=METHODS.get(r['method'], 'Не указан')))
    rows.sort(key=lambda r: r['day'])
    result = dict(count=len(rows), period_paid=str(period_paid), all_paid=str(all_paid),
                  debt=str(debt), payment_scope=('Все даты' if not (start or end) else
                      (str(start) if start else 'С начала учёта')+' — '+(str(end) if end else 'Без ограничения')),
                  rows=rows[:MAX_ROWS])
    if client:
        result['client'] = client.name
        if args.get('id') or args.get('group_name'):
            result['session_paid'] = str(sum((Decimal(r['amount']) for p in
                GroupParticipant.objects.filter(session__in=sessions,client__business=b)
                for r in history(p)), Decimal(0)))
    if args.get('id') or args.get('group_name'):
        result['group_name'] = sessions.first().name
    if args.get('session_day'):
        result['session_day'] = args['session_day']
    if len(rows) > MAX_ROWS:
        result['note'] = f'Показаны первые {MAX_ROWS} из {len(rows)} платежей. Итоги рассчитаны по всем.'
    # Legacy paid_at fallback reports the historical amount, with unspecified method.
    return result


def history_intent(text):
    n = text.casefold().replace('ё', 'е')
    return (bool(re.search(r'группов|заняти', n))
            and bool(re.search(r'платеж|оплат|предоплат|поступлен', n))
            and bool(re.search(r'истори|отдельн|кажд|список|все оплат|все платеж|всех оплат|всех платеж|какие (?:были )?оплат|какие (?:были )?платеж|разбивк|детализац|(?:покаж\w*|вывед\w*)\s+(?:мне\s+)?(?:платежи|оплаты|поступления)', n)))


def request(b, text):
    """Conservative read shortcut; other wording remains available to the model."""
    n = text.casefold().replace('ё', 'е').strip()
    if not history_intent(text):
        return None
    if not re.search(r'^(покаж|вывед|расскаж|дай\b|хочу|мне нужны|истори|какие|сколько|посчитай|рассчитай)', n):
        return None
    if re.search(r'\b(?:внеси|прими|запиши|оплати|удали|отмени|измени|верни|создай|добавь|оформи)\b', n):
        return None
    require(b, 'groups')
    args = {}
    group_names = list(GroupSession.objects.filter(business=b).order_by().values_list('name', flat=True).distinct())
    selected = [x for x in group_names if mentioned(x, n)]
    # A longer full name takes precedence over a shorter part of that name.
    selected = [x for x in selected if not any(len(words(y)) > len(words(x)) and mentioned(x, y) for y in selected)]
    if not selected and 'группов' not in n:
        return None
    if len(selected) > 1:
        raise ValueError('Уточните название группового занятия.')
    if selected:
        args['group_name'] = selected[0]
    elif re.search(r'\b(?:занятие|занятия|занятии|занятие\s+с)\s+(?:[«"]|\S)', n) and not re.search(r'все|всех|групповые занятия|по занятиям', n):
        return None
    quoted = re.findall(r'[«"]([^»"]+)[»"]', text)
    clients = [c for c in Client.objects.filter(business=b).only('pk','name') if mentioned(c.name, n)]
    clients = [c for c in clients if not any(len(words(d.name)) > len(words(c.name)) and mentioned(c.name, d.name) for d in clients)]
    if len(clients) > 1:
        raise ValueError('Уточните имя клиента.')
    if clients:
        args['client_id'] = clients[0].pk
    elif re.search(r'\b(?:клиента|клиенту|клиентом|от клиента)\b', n) and not re.search(r'всех клиентов|все клиенты', n):
        return None
    if any(not (selected and same_name(q, selected[0])) and not (clients and same_name(q, clients[0].name)) for q in quoted):
        return None
    # Exact dates with an explicit session marker are session filters; month periods
    # refer to payments. Ambiguous days go to the planner rather than guessing.
    month_pattern = '|'.join(MONTHS + GENITIVE + ['марте','мае','июне','июле','августе','сентябре','октябре','ноябре','декабре','январе','феврале','апреле'])
    exact = list(re.finditer(r'(?<!\d)(?:\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4}|\d{1,2}\s+(?:'+'|'.join(GENITIVE)+r')(?:\s+\d{4})?)(?!\d)', n))
    if len(exact)>1:
        return None
    today = timezone.localdate()
    if exact:
        d = exact[0].group()
        try:
            if '-' in d: day = iso(d)
            elif '.' in d:
                dd, mm, yy = map(int, d.split('.')); day = date(yy,mm,dd)
            else:
                v=d.split(); day=date(int(v[2]) if len(v)>2 else today.year, GENITIVE.index(v[1])+1, int(v[0]))
        except ValueError:
            raise ValueError('Уточните дату.')
        before=n[:exact[0].start()]
        if re.search(r'(?:платеж|оплат|поступлен)[^,.!?]{0,45}(?:\bза\b|\bот\b|\bна\b)\s*$',before) and not re.search(r'заняти[^,.!?]*$',before):
            args.update(payment_start=str(day),payment_end=str(day))
        elif selected and re.search(r'заняти[^,.!?]*$',before):
            args['session_day']=str(day)
        else:
            return None
    else:
        mo = re.search(r'\b(?:за|в)\s+('+month_pattern+r')(?:\s+(\d{4}))?\b', n)
        if mo:
            key=mo[1]; idx=next((i for i,x in enumerate(MONTHS) if key[:3]==x[:3]),None)
            if idx is None: return None
            year=int(mo[2] or today.year); month=idx+1
            args.update(payment_start=str(date(year,month,1)), payment_end=str(date(year,month,calendar.monthrange(year,month)[1])))
        elif re.search(r'\b(?:сегодня|вчера|завтра|месяц|неделю|год|период|прошл\w+|последн\w+)\b', n):
            return None
    if selected and not args.get('session_day') and not re.search(r'все занятия|всех заняти|по всем|групповых занятий|за (?:весь|всю)',n):
        if GroupSession.objects.filter(business=b,name__iexact=selected[0]).count()>1 and not args.get('payment_start'):
            raise ValueError('Есть несколько занятий с этим названием. Уточните дату занятия или попросите отчёт по всем занятиям.')
    if not (selected or clients or re.search(r'все|всех|групповых занятий|по группам|по занятиям',n)):
        return None
    return [{'action':'group_payment_history','args':args}]
