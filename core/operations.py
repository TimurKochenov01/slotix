from calendar import monthrange
from datetime import date,timedelta
from .adaptive import enabled
from decimal import Decimal,InvalidOperation
from uuid import uuid4
from django import forms
from django.db import transaction
from django.utils import timezone
from . import models as m
from .constructor import lock,section_for,display_value
from .ai_requirements import require

ACTIONS={
'outlet':('Добавить филиал или склад','name address'),
'move':('Переместить запас','product source target quantity'),
'sell':('Продать в филиале с полной оплатой','product branch quantity method'),
'order':('Создать заказ по карточке','amount product_optional units'),
'route':('Запланировать рейс','staff route day amount'),
'cost':('Провести транспортный расход','amount note'),
'hours':('Начислить по табелю',''),
'cycle':('Настроить периодическое начисление','day period amount'),
'stop':('Остановить начисления',''),
'asset':('Рассчитать амортизацию и назначить ТО','day life service amount'),
'message':('Добавить сообщение в историю','author note'),
'deadline':('Назначить срок ответа','staff day'),
'paper':('Сформировать документ','paper party amount day note'),
}
def fields(b,action,data=None,initial=None):
    form=forms.Form(data,initial=initial,auto_id='id_'+action+'_%s')
    products=b.stock_products.order_by('name')
    outlets=m.Outlet.objects.filter(business=b)
    def ref(q,label,optional=False):
        return forms.ModelChoiceField(q,label=label,required=not optional,empty_label='Основной склад' if optional else '—')
    def num(label,minimum=1,maximum=1000000):
        return forms.IntegerField(label=label,min_value=minimum,max_value=maximum)
    opts=dict(name=forms.CharField(label='Название',max_length=100),address=forms.CharField(label='Адрес',max_length=200,required=False),
        product=ref(products,'Товар'),product_optional=forms.ModelChoiceField(products,label='Списать материал',required=False),
        branch=ref(outlets,'Точка продажи'),source=ref(outlets,'Откуда',True),target=ref(outlets,'Куда',True),
        quantity=num('Количество'),units=forms.IntegerField(label='Количество материала',required=False,min_value=1,max_value=1000000),
        staff=ref(b.staff.filter(active=True),'Ответственный'),route=forms.CharField(label='Пункты маршрута по порядку',widget=forms.Textarea,max_length=1000),
        day=forms.DateField(label={'asset':'Начало эксплуатации','deadline':'Ответить до','cycle':'Первое начисление','paper':'Действует до'}.get(action,'Дата рейса'),widget=forms.DateInput(attrs={'type':'date'})),
        amount=forms.DecimalField(label={'asset':'Начальная стоимость','route':'Бюджет рейса'}.get(action,'Сумма, ₽'),min_value=Decimal('.01'),max_digits=10,decimal_places=2),
        note=forms.CharField(label='Текст / назначение',max_length=1800,widget=forms.Textarea),
        method=forms.ChoiceField(label='Оплата',choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод')]),
        period=forms.ChoiceField(label='Период',choices=[('0','Неделя'),('1','Месяц'),('3','Квартал'),('12','Год')]),
        life=num('Срок службы, мес.',1,600),service=num('Интервал ТО, дней',1,3650),
        party=forms.CharField(label='Контрагент',max_length=150),author=forms.ChoiceField(label='Отправитель',choices=[('Сотрудник','Сотрудник'),('Клиент','Клиент')]),
        paper=forms.ChoiceField(label='Вид',choices=[(x,x) for x in ['Коммерческое предложение','Договор','Счёт','Акт']]))
    for k in ACTIONS[action][1].split(): form.fields[k]=opts[k]
    if not enabled(b,'staff'):form.fields.pop('staff',None)
    if not enabled(b,'inventory'):
        form.fields.pop('product_optional',None)
        form.fields.pop('units',None)
    return form

def adjust(b,p,location,delta):
    if location:
        bin,_=m.BinBalance.objects.select_for_update().get_or_create(product=p,outlet=location)
        if bin.quantity+delta<0: raise ValueError('Недостаточно товара в филиале.')
        bin.quantity+=delta
        bin.save()
    else:
        if p.quantity+delta<0: raise ValueError('Недостаточно товара на основном складе.')
        p.quantity+=delta
        p.save(update_fields=['quantity'])
        m.StockMovement.objects.create(product=p,delta=delta)

def task(b,r,title,day,staff=None):
    return m.CustomTask.objects.create(business=b,record=r,title=title[:160],due=day,staff=staff)

def record_for(b,pk):
    r=m.CustomRecord.objects.select_related('section').filter(section__business=b,section__archived=False,archived=False,pk=pk).first()
    if not r: raise ValueError('Карточка недоступна.')
    require(b,r.section.nav_key)
    return r

def validate(b,a,raw,rid=None):
    if a not in ACTIONS: raise ValueError('Неизвестная операция.')
    if a in ('move','outlet','sell'):
        require(b,'outlets','inventory')
        if a=='sell': require(b,'sales')
        r=None
    else: r=record_for(b,rid)
    if a=='hours': require(b,'payroll','staff')
    if a in ('order','cycle'): require(b,'workorders')
    if a=='cost': require(b,'finance')
    if a in ('deadline','asset','route'): require(b,'custom_tasks')
    f=fields(b,a,raw)
    if not f.is_valid(): raise ValueError(f.errors.as_text())
    d=f.cleaned_data
    if a=='cycle' and m.Cycle.objects.filter(record=r,active=True).exists(): raise ValueError('Сначала остановите текущее расписание.')
    if a=='move' and d['source']==d['target']: raise ValueError('Укажите разные склады.')
    if a=='order' and bool(d.get('units'))!=bool(d.get('product_optional')): raise ValueError('Материал и количество указываются вместе.')
    if a=='order' and d.get('units'): require(b,'inventory')
    return r,d

@transaction.atomic
def perform(b,a,raw,token,rid=None):
    b=lock(b)
    r,d=validate(b,a,raw,rid)
    key=f'{a}:{r.pk}' if a in ('hours','order','asset') else 'request:'+str(token)
    if m.Operation.objects.filter(business=b,key=key).exists(): raise ValueError('Операция уже выполнена.')
    today=timezone.localdate()
    data={k:str(v) if v is not None else '' for k,v in d.items()}
    op=m.Operation(business=b,record=r,key=key,action=a,data=data,title=ACTIONS[a][0])
    if r: op.title+=' · '+r.title
    if a=='outlet':
        op.outlet=m.Outlet.objects.create(business=b,**d)
        op.title+=' · '+d['name']
    elif a in ('move','sell'):
        p=b.stock_products.select_for_update().get(pk=d['product'].pk)
        n=d['quantity']
        source=d.get('source') if a=='move' else d['branch']
        dest=d.get('target')
        adjust(b,p,source,-n)
        adjust(b,p,dest,n)
        op.outlet=source or dest
        op.title=f'{p.name} × {n} · {source or "Основной"} → {dest or "Основной"}'
        if a=='sell':
            from .retail import create_receipt
            uid=str(uuid4())
            create_receipt(b,[(p.pk,n,p.retail_price)],None,n*p.retail_price,d['method'],uid)
            op.receipt=m.RetailReceipt.objects.get(business=b,token=uid)
            op.title=f'Продажа · {source} · {p.name} × {n}'[:240]
            data['amount']=str(n*p.retail_price)
    elif a=='order':
        if d.get('units'):
            p=b.stock_products.select_for_update().get(pk=d.get('product_optional').pk)
            adjust(b,p,None,-d.get('units'))
            cost=p.cost*d.get('units')
            if cost:
                if cost>Decimal('9999999999.99'): raise ValueError('Слишком большая себестоимость.')
                data['material_cost']=str(cost)
        op.order=b.workorders.create(title=r.title,price=d['amount'],client=b.clients.filter(pk=r.values.get('client')).first() if enabled(b,'clients') and r.section.fields.filter(code='client',kind='client').exists() else None,deadline=r.due)
    elif a=='cost':
        op.expense=b.expenses.create(day=today,title=d['note'][:150],amount=d['amount'])
    elif a in ('route','deadline'):
        r.due=d['day'];r.save(update_fields=['due','updated_at'])
        task(b,r,('Рейс · ' if a=='route' else 'Ответить · ')+r.title,r.due,d.get('staff'))
    elif a=='hours':
        if r.section.template_key!='preset:time' or not r.status or not r.status.closed: raise ValueError('Нужен подтверждённый табель.')
        v=r.values
        employee=b.staff.filter(pk=v.get('staff')).first()
        if not employee or not all(v.get(k) for k in ['day','hours','rate']): raise ValueError('Заполните сотрудника, дату, часы и ставку.')
        month=date.fromisoformat(v['day']).replace(day=1)
        if min(Decimal(v['hours']),Decimal(v['rate']))<=0: raise ValueError('Нужны положительные часы и ставка.')
        amount=(Decimal(v['hours'])*Decimal(v['rate'])).quantize(Decimal('.01'))
        pay,_=m.PayrollAccrual.objects.get_or_create(business=b,staff=employee,month=month,kind='timesheet',defaults={'amount':0})
        pay.amount+=amount
        pay.full_clean();pay.save()
        data.update(amount=str(amount),staff=employee.name,month=str(month))
    elif a=='cycle':
        m.Cycle.objects.update_or_create(record=r,defaults=dict(start=d['day'],next_day=d['day'],months=int(d['period']),amount=d['amount'],active=True))
        tick(b,today,r.pk)
    elif a=='stop':
        if not m.Cycle.objects.filter(record=r,active=True).update(active=False): raise ValueError('Нет активного расписания.')
    elif a=='asset':
        task(b,r,'ТО · '+r.title,d['day']+timedelta(days=d['service']))
    elif a=='paper':
        op.title=d['paper']+' · '+r.title
        data['issuer']=b.name
    op.title=op.title[:240]
    op.save()
    return op

@transaction.atomic
def tick(b,today,rid=None):
    b=lock(b)
    qs=m.Cycle.objects.filter(record__section__business=b,record__archived=False,record__section__archived=False,active=True,next_day__lte=today)
    if rid: qs=qs.filter(record_id=rid)
    from .modules import core_enabled
    if core_enabled(b,'workorders'):
        for c in qs.select_related('record__section'):
            r=c.record
            if not (b.module_preferences or {}).get(r.section.nav_key,True): continue
            for _ in range(100):
                day=c.next_day
                if day>today: break
                key=f'cycle:{r.pk}:{day}'
                if not m.Operation.objects.filter(business=b,key=key).exists():
                    client=b.clients.filter(pk=r.values.get('client')).first() if enabled(b,'clients') and r.section.fields.filter(code='client',kind='client').exists() else None
                    order=b.workorders.create(title=r.title,day=day,price=c.amount,client=client)
                    m.Operation.objects.create(business=b,record=r,key=key,action='charge',order=order,title=f'Начисление {day} · {r.title}',data={'amount':str(c.amount)})
                if c.months:
                    y,i=divmod(day.month-1+c.months,12)
                    c.next_day=date(day.year+y,i+1,min(c.start.day,monthrange(day.year+y,i+1)[1]))
                else: c.next_day=day+timedelta(days=7)
            c.save()
    if not (b.module_preferences or {}).get('custom_tasks'): return
    for op in m.Operation.objects.filter(business=b,action='asset',record__archived=False,record__section__archived=False):
        start=date.fromisoformat(op.data['day'])
        interval=int(op.data['service'])
        if today>=start+timedelta(days=interval) and not op.record.tasks.filter(title__startswith='ТО · ',done=False).exists():
            task(b,op.record,'ТО · '+op.record.title,start+timedelta(days=interval*((today-start).days//interval+1)))

def automate(record,event):
    if not (record.section.business.module_preferences or {}).get('custom_tasks'): return
    for rule in m.Workflow.objects.filter(section=record.section,active=True).select_related('field'):
        if rule.status_id and record.status_id!=rule.status_id: continue
        if rule.field_id:
            if rule.field.archived: continue
            raw=display_value(rule.field,record,list(record.section.fields.filter(archived=False)))
            if rule.comparison=='eq' and raw.casefold()!=rule.value.casefold(): continue
            if rule.comparison=='has' and rule.value.casefold() not in raw.casefold(): continue
            if rule.comparison in ('gt','lt'):
                try:
                    if not (Decimal(raw)>Decimal(rule.value) if rule.comparison=='gt' else Decimal(raw)<Decimal(rule.value)): continue
                except InvalidOperation: continue
        if rule.order_amount_id and not rule.order_amount.archived and not m.Operation.objects.filter(record=record,action='order').exists():
            price=display_value(rule.order_amount,record,list(record.section.fields.filter(archived=False)))
            if not price: raise ValueError('Для автоматического заказа заполните поле суммы.')
            perform(record.section.business,'order',{'amount':price},uuid4(),record.pk)
        for i,title in enumerate(rule.tasks):
            task(record.section.business,record,title,timezone.localdate()+timedelta(days=i))
