import re
from datetime import timedelta
from django.utils import timezone
from .ai_configuration import catalog
from .models import Staff
from .ai_requirements import require

ALIASES={'почасовой тариф':'hourly','почасовую оплату':'hourly','таймер аренды':'hourly.timer','продление аренды':'hourly.extend','помещения':'rooms','групповые занятия':'groups','групповых занятий':'groups','склад':'inventory','учёт зарплаты':'payroll','учет зарплаты':'payroll','зарплату':'payroll','графики сотрудников':'staff.schedules','финансы':'finance','абонементы':'passes','сотрудников':'staff','клиентов':'clients','услуги':'services','записи':'bookings'}
def normalize(text):
    return re.sub(r'[^а-яa-z0-9.]+', ' ', text.casefold().replace('ё','е')).strip(' .')


def resolve(items, phrase):
    phrase=normalize(phrase)
    phrase=re.sub(r'^(?:модуль|раздел|функцию|настройку|опцию) ', '', phrase)
    phrase=re.sub(r' (?:в crm|в моей crm)$', '', phrase)
    aliases={}
    def add(label,key):
        aliases.setdefault(normalize(label),set()).add(key)
    for key,item in items.items():
        add(key,key); add(item['label'],key)
        if '.' in key:
            parent=items[key.split('.')[0]]['label']
            add(parent+' '+item['label'],key); add(item['label']+' '+parent,key)
    for label,key in ALIASES.items():
        if key in items: add(label,key)
    candidates=aliases.get(phrase,set())
    if not candidates:
        def stem(word):
            return re.sub(r'(иями|ами|ями|ого|ому|ыми|ими|ая|яя|ую|юю|ые|ие|ой|ый|ий|ов|ев|ам|ям|ах|ях|а|я|ы|и|у|ю|е|о)$','',word) if len(word)>4 else word
        target=sorted(map(stem,phrase.split()))
        candidates=set().union(*(keys for label,keys in aliases.items() if sorted(map(stem,label.split()))==target))
    if len(candidates)>1:
        raise ValueError('Уточните настройку: '+', '.join((items[k.split('.')[0]]['label']+' / ' if '.' in k else '')+items[k]['label'] for k in sorted(candidates)))
    return next(iter(candidates),None)


def parse(b,text):
    n=normalize(text); items=catalog(b)
    if n in ('покажи настройки моей crm','покажи настройки crm','покажи настройки','какие модули у меня включены','какие модули включены','покажи все настройки','покажи все функции','покажи все модули'):
        return [{'action':'settings_list','args':{}}]
    m=re.fullmatch(r'(включи|отключи|активируй|деактивируй|подключи|выключи|включить|отключить|подключить|выключить|активировать|деактивировать) (.+)',n)
    if m:
        value=m[1] in ('включи','активируй','подключи','включить','подключить','активировать')
        target=m[2]; key=resolve(items,target)
        if key: changes={key:value}
        else:
            parts=re.split(r'\s+и\s+|\s+также\s+',target)
            keys=[resolve(items,part) for part in parts]
            if not all(keys): raise ValueError('Не удалось однозначно определить настройку. Напишите «Покажи все настройки» и используйте название из списка.')
            changes={k:value for k in keys}
        return [{'action':'settings_change','args':{'changes':changes}}]
    m=re.fullmatch(r'(добавь|убери) (.+?) (?:в|из) нижне(?:е|го) меню',n)
    if m:
        key=resolve(items,m[2])
        if key: return [{'action':'settings_change','args':{'nav_add' if m[1]=='добавь' else 'nav_remove':[key]}}]
    m=re.fullmatch(r'(?:измени|поменяй|установи) (?:основной )?цвет crm на (.+)',text.casefold().strip(' .!?'))
    if m:
        color={'синий':'#2563eb','красный':'#dc2626','зелёный':'#16a34a','зеленый':'#16a34a','фиолетовый':'#7254dc'}.get(m[1],m[1]); return [{'action':'settings_change','args':{'color':color}}]
    return None


def group_create(b,text):
    m=re.fullmatch(r'создай групповое занятие [«\"](.+?)[»\"] на (сегодня|завтра) с (\d{2}:\d{2}) до (\d{2}:\d{2})\.\s*тренер\s*[—–:-]\s*(.+?),\s*вместимость (\d+) человек,\s*стоимость посещения (\d+(?:[.,]\d{1,2})?) рублей\.?',text.strip(),re.I)
    if not m: return None
    require(b,'groups')
    name,day,start,end,trainer,capacity,price=m.groups(); staff=list(Staff.objects.filter(business=b,active=True,name__iexact=trainer.strip())[:2])
    if len(staff)!=1: raise ValueError('Уточните точное имя тренера.')
    day=timezone.localdate()+timedelta(days=day.casefold()=='завтра'); items=catalog(b)
    steps=[]
    steps.append({'action':'group_create','args':dict(name=name,staff_id=staff[0].pk,staff_name=staff[0].name,start=f'{day}T{start}',end=f'{day}T{end}',capacity=int(capacity),price=price.replace(',','.'))})
    return steps


def group_join(b,text):
    from .models import Client, GroupSession
    from .ai_payment_reports import matches, words
    from .ai_groups import join_preview
    m=re.fullmatch(r'запиши\s+(?:клиента\s+)?(.+?)\s+на\s+(?:групповое\s+)?занятие\s+[«"](.+?)[»"]\s+(сегодня|завтра|\d{2}\.\d{2}\.\d{4})[.!]?',text.strip(),re.I)
    if not m: return None
    require(b,'groups')
    name,group,day=m.groups()
    from datetime import datetime
    day=timezone.localdate()+timedelta(days=day.casefold()=='завтра') if day.casefold() in ('сегодня','завтра') else datetime.strptime(day,'%d.%m.%Y').date()
    clients=Client.objects.filter(business=b)
    found=list(clients.filter(name__iexact=name.strip())[:2])
    if not found:
        found=[c for c in clients.iterator() if len(words(c.name))==len(words(name)) and matches(c.name,name) and matches(name,c.name)]
    if len(found)!=1: raise ValueError('Уточните точное имя клиента: совпадений '+str(len(found))+'.')
    sessions=list(GroupSession.objects.filter(business=b,name__iexact=group.strip(),start__date=day,status='planned')[:2])
    if len(sessions)!=1: raise ValueError('Уточните название, дату и время занятия: совпадений '+str(len(sessions))+'.')
    args={'id':sessions[0].pk,'client_id':found[0].pk}
    join_preview(b,args)
    return [{'action':'group_join','args':args}]


def group_request(b,text):
    from datetime import datetime
    from decimal import Decimal
    from .models import GroupSession
    from .ai_payment_reports import matches, words
    n=text.casefold().strip()
    if not re.search(r'группов|заняти',n): return None
    from .ai_group_history import history_intent
    if history_intent(text): return None
    reading=bool(re.match(r'покажи|выведи|кто|сколько|какие',n))
    attending=bool(re.match(r'отметь',n) and 'посет' in n)
    if not (reading or attending): return None
    require(b,'groups')
    title=re.search(r'[«"]([^»"]+)[»"]',text)
    day=None
    if 'завтра' in n: day=timezone.localdate()+timedelta(days=1)
    elif 'сегодня' in n: day=timezone.localdate()
    else:
        d=re.search(r'\b\d{2}\.\d{2}\.\d{4}\b',n)
        if d: day=datetime.strptime(d[0],'%d.%m.%Y').date()
        else:
            months='января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
            d=re.search(r'\b(\d{1,2})\s+('+'|'.join(months)+r')(?:\s+(\d{4}))?\b',n)
            if d: day=datetime(int(d[3] or timezone.localdate().year),months.index(d[2])+1,int(d[1])).date()
    args={}
    if day: args.update(period='custom',start=str(day),end=str(day))
    if title: args['search']=title[1]
    if reading and not re.search(r'участник|кто запис',n):
        if re.search(r'выручк|аналитик|отч[её]т',n): return None
        return [{'action':'group_list','args':args}]
    q=GroupSession.objects.filter(business=b)
    if title: q=q.filter(name__iexact=title[1])
    if day: q=q.filter(start__date=day)
    found=list(q[:2])
    if len(found)!=1: raise ValueError('Уточните название и дату занятия.')
    s=found[0]
    if reading: return [{'action':'group_participants','args':{'id':s.pk}}]
    name=re.search(r'^отметь\s+(.+?)\s+как\s+посет',text,re.I)
    if not name: return None
    ps=[p for p in s.participants.select_related('client') if len(words(p.client.name))==len(words(name[1])) and matches(p.client.name,name[1]) and matches(name[1],p.client.name)]
    if len(ps)!=1: raise ValueError('Уточните имя участника.')
    p=ps[0]; a={'id':s.pk,'participant_id':p.pk}
    if s.start>timezone.now(): raise ValueError('Занятие ещё не началось. Посещение нельзя отметить заранее.')
    steps=[{'action':'group_attend','args':a}] if p.status!='done' else []
    if 'оплатил' in n:
        amount=re.search(r'оплатил\s+(\d+(?:[.,]\d{1,2})?)\s*(?:руб|₽)',n)
        if not amount or Decimal(amount[1].replace(',','.'))!=p.price: raise ValueError('Укажите полную стоимость посещения.')
        if p.subscription_id or p.paid_at: raise ValueError('Посещение уже оплачено или покрыто абонементом.')
        steps.append({'action':'group_pay','args':a})
    if not steps: raise ValueError('Посещение уже отмечено.')
    return steps


def group_payment_request(b,text):
    from .models import GroupSession
    from .ai_payment_reports import matches, words
    from .group_payments import paid, history
    from uuid import uuid4
    from decimal import Decimal
    m=re.fullmatch(r'(?:прими|внеси|запиши)\s+(?:предоплату|оплату|платёж|платеж)\s+(\d+(?:[.,]\d{1,2})?)\s*(?:рублей|рубля|рубль|₽)\s+(наличными|картой|переводом)\s+от\s+(.+?)\s+за\s+(?:групповое\s+)?занятие\s+[«"](.+?)[»"]\s+(сегодня|завтра)[.!]?',text.strip(),re.I)
    if not m: return None
    amount,method,name,title,day=m.groups()
    require(b,'groups')
    day=timezone.localdate()+timedelta(days=day.casefold()=='завтра')
    sessions=list(GroupSession.objects.filter(business=b,name__iexact=title,start__date=day).exclude(status='cancelled')[:2])
    if len(sessions)!=1: raise ValueError('Уточните занятие.')
    s=sessions[0]; ps=[p for p in s.participants.select_related('client') if len(words(p.client.name))==len(words(name)) and matches(p.client.name,name) and matches(name,p.client.name)]
    if len(ps)!=1: raise ValueError('Уточните участника.')
    p=ps[0]; old=paid(p); amount=Decimal(amount.replace(',','.'))
    if p.subscription_id or p.status=='cancelled' or amount<=0 or old+amount>p.price: raise ValueError('Оплата недоступна или превышает остаток.')
    return [{'action':'group_pay','args':dict(id=s.pk,participant_id=p.pk,client=p.client.name,name=s.name,amount=str(amount),method={'наличными':'cash','картой':'card','переводом':'transfer'}[method.casefold()],expected=str(old),token=uuid4().hex)}]
