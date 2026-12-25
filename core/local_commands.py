"""Small deterministic subset. All writes require a reviewed session snapshot."""
import re
from decimal import Decimal
from uuid import uuid4
from django.db import transaction
from .constructor import lock
from .models import Operation,StockMovement
from .ai_requirements import require

LINE=re.compile(r'(\d{1,7})\s+(?:(?:банок|банки|банку|бутылок|бутылки|бутылку|шт\.?|штук)\s+)?(.{1,120}?)\s+[-—–]\s*(\d{1,8}(?:[.,]\d{1,2})?)\s*(?:₽|рублей|рубля|рубль|руб\.?)?(?:\s*/\s*шт\.?)?',re.I)

def parse(text):
    s=text.casefold().strip(' .?!')
    m=re.fullmatch(r'(?:(?:покажи|посчитай|расс?читай|какая) )?(?:выручк[ау]|прибыль|финансы|финансовый отч[её]т)(?: за)? (сегодня|вчера|неделю|месяц)',s)
    if m:
        period=dict(сегодня='today',вчера='yesterday',неделю='week',месяц='month')[m[1]]
        return [dict(action='finance_report',args={'period':period})]
    if s in ('остатки на складе','покажи остатки на складе','покажи склад','что на складе'):
        return [dict(action='stock_list',args={})]
    if s in ('покажи заказы','покажи список заказов','список заказов'):
        return [dict(action='orders_list',args={'mode':'list'})]
    if s in ('покажи список клиентов','покажи клиентов','список клиентов'):
        return [dict(action='records',args={'entity':'clients'})]
    head=re.match(r'^(?:добавь|добавить|внеси) на склад\s*:\s*',text,re.I)
    if not head: return
    lines=[l.strip() for l in text[head.end():].splitlines() if l.strip()]
    if not 1<=len(lines)<=50: raise ValueError('Укажите от 1 до 50 позиций.')
    entries=[]
    seen=set()
    for i,line in enumerate(lines,1):
        match=LINE.fullmatch(line)
        if not match: raise ValueError(f'Строка {i}. Нужны количество, название и розничная цена. Например «15 банок Cola 0,33 — 100 рублей/шт».')
        qty,name,price=match.groups()
        name=name.strip()
        if not name or name.casefold() in seen or int(qty)<1: raise ValueError(f'Проверьте название, повторы и количество в строке {i}.')
        seen.add(name.casefold())
        entries.append([name,int(qty),str(Decimal(price.replace(',','.')))])
    return [dict(action='stock_batch',args={'entries':entries,'key':str(uuid4())})]

def prepare(b,args):
    require(b,'inventory')
    names={x[0].casefold() for x in args['entries']}
    existing={}
    for p in b.stock_products.only('name','quantity','retail_price').iterator():
        k=p.name.casefold()
        if k not in names: continue
        if k in existing: raise ValueError('Несколько товаров с названием '+p.name+'. Уточните карточки на складе.')
        existing[k]=p
    rows=[]
    for name,n,price in args['entries']:
        p=existing.get(name.casefold())
        if p and p.retail_price!=Decimal(price):
            raise ValueError(f'{name} уже есть по цене {p.retail_price} ₽. Измените цену отдельно или укажите текущую.')
        before=p.quantity if p else 0
        if before+n>2147483647: raise ValueError('Превышен допустимый остаток.')
        rows.append(dict(id=p.pk if p else None,name=name,previous_quantity=before,delta=n,quantity=before+n,retail_price=price))
    return rows

def review(b,args):
    args['snapshot']=rows=prepare(b,args)
    lines=['Пополнение основного склада. Цены розничные. У новых товаров себестоимость 0 ₽. Расход и закупка не создаются.']
    for x in rows:
        prefix='Новый · ' if not x['id'] else ''
        lines.append(f"{prefix}{x['name']} · {x['previous_quantity']} → {x['quantity']} шт. · {x['retail_price']} ₽/шт.")
    return '\n'.join(lines)

@transaction.atomic
def apply(b,args):
    b=lock(b)
    rows=prepare(b,args)
    if rows!=args.get('snapshot'): raise ValueError('Остатки изменились. Повторите команду.')
    key='batch:'+args['key']
    if Operation.objects.filter(business=b,key=key).exists(): raise ValueError('Список уже проведён.')
    for x in rows:
        p=b.stock_products.get(pk=x['id']) if x['id'] else b.stock_products.create(name=x['name'],retail_price=x['retail_price'])
        p.quantity=x['quantity']
        p.save(update_fields=['quantity'])
        x['id']=p.pk
        StockMovement.objects.create(product=p,delta=x['delta'])
    Operation.objects.create(business=b,key=key,action='stock_batch',title='Пополнение основного склада',data={'rows':rows})
    return {'rows':rows}

def order_payment(b,text):
    """Recognize explicit payments against an unambiguous named order or ID."""
    text=' '.join(text.strip().split())
    suffix=r'(?:[.!?]\s*(?:запиши оплату(?: и скажи,? сколько осталось получить)?|))?[.!?]?'
    amount=r'(\d[\d \u00a0]{0,12}(?:[,.]\d{1,2})?)\s*(?:₽|рублей|рубля|рубль|руб\.?)'
    m=re.fullmatch(r'по заказу\s+(?:на\s+)?(.+?)\s+(?:мне\s+)?(?:доплатили|оплатили|внесли|перевели)\s+(?:ещ[её]\s+)?'+amount+suffix,text,re.I)
    if not m:
        m=re.fullmatch(r'(?:запиши|добавь|внеси)\s+оплату\s+(?:по заказу|заказа)\s+(.+?)\s+(?:на\s+)?'+amount+suffix,text,re.I)
    if not m:return
    require(b,'workorders')
    name=m[1].strip(' «»"')
    orders=b.workorders.exclude(status='cancelled')
    ident=re.fullmatch(r'(?:№|#|id\s*)\s*(\d+)',name,re.I)
    if ident:matches=list(orders.filter(pk=ident[1])[:2])
    else:
        # Whole-title match first, then reject ambiguous partial matches.
        matches=list(orders.filter(title__iexact=name)[:2])
        if not matches:
            # Recognize Russian case endings without guessing between similar titles.
            def stem(s):
                return [re.sub(r'[а-я]$', '', word) if len(word)>=4 and word[-1] in 'аяуюыие' else word
                    for word in re.findall(r'\w+',s.casefold().replace('ё','е'))]
            matches=[o for o in orders.only('id','title') if stem(name)==stem(o.title)][:2]
    if len(matches)!=1:raise ValueError('Уточните номер заказа: найдено '+('несколько записей' if matches else '0 записей')+'.')
    value=Decimal(m[2].replace(' ','').replace('\u00a0','').replace(',','.'))
    return [dict(action='order_update',args=dict(id=matches[0].pk,paid_add=str(value)))]
