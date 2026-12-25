"""Business-specific presentation. Codes and foreign keys never depend on a translated label."""
from decimal import Decimal
from django import forms
from django.db import transaction
from django.shortcuts import render,redirect
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
from django.views.decorators.clickjacking import xframe_options_exempt
from django.utils import timezone
from .modules import CORE,CATALOG,feature_enabled
from .constructor import lock,section_for
from .workspaces import active_business

# layout, singular action, focus field, amount and business operation
VIEWS={
 'leads':('board','Заявка','client','budget','Сумма заявок','Оформить заказ'),
 'jobs':('board','Задача','staff','priority','Приоритет','Назначить срок'),
 'delivery':('dispatch','Доставка','address','fee','Стоимость доставок','Запланировать рейс'),
 'documents':('register','Документ','number','signed','Дата подписания','Подготовить документ'),
 'estimate':('sheet','Смета','client','total','Стоимость работ','Создать заказ'),
 'recurring':('agenda','Платёж','payment_date','amount','Сумма платежей','Настроить начисления'),
 'support':('inbox','Обращение','message','priority','Приоритет','Ответить'),
 'assets':('gallery','Оборудование','serial','cost','Стоимость активов','Назначить ТО'),
 'time':('sheet','Смена','day','total','Начислено по табелю','Начислить'),
 'courses':('agenda','Программа','start','price','Стоимость программ','Документы'),
 'sites':('board','Объект','address','budget','Бюджет объектов','Открыть заказ'),
 'properties':('gallery','Объект','address','price','Общая стоимость','Документы'),
 'production_plan':('board','Задание','product','quantity','Запланировано единиц','Выпуск продукции'),
}
BASE={
 'clients':{'name':'Имя','phone':'Телефон','telegram':'Telegram','notes':'Заметки','email':'Email','birthday':'Дата рождения','address':'Адрес','source':'Источник'},
 'services':{'name':'Название','description':'Описание','price':'Цена, ₽','duration':'Длительность, мин','active':'Активна','category':'Категория','deposit':'Предоплата, ₽'},
 'staff':{'name':'Имя','services':'Услуги','active':'Активен','commission':'Процент от услуг'},
 'inventory':{'name':'Название','retail_price':'Розничная цена, ₽','cost':'Закупочная цена, ₽','minimum':'Минимальный остаток','unit':'Единица','supplier':'Поставщик'},
 'workorders':{'new_client':'Клиент','staff':'Ответственный сотрудник','title':'Название заказа','price':'Стоимость, ₽','paid':'Оплачено, ₽','day':'Дата','deadline':'Срок','status':'Статус','notes':'Заметки','revisions':'Правки'},
 'bookings':{'new_client_name':'Имя клиента','new_client_phone':'Телефон','service':'Услуга','staff':'Сотрудник','start':'Начало','status':'Статус','manual_price':'Стоимость, ₽'},
}
OPTIONAL={'clients':set(BASE['clients'])-{'name'},'services':{'description','category'},'workorders':{'notes','deadline','new_client','staff'},'bookings':{'new_client_phone','new_client_name'},'staff':set(),'inventory':{'supplier'}}
GATES={'clients':dict.fromkeys(['email','birthday','address','source'],'fields'),'services':{'category':'categories','deposit':'deposit'},'staff':{'commission':'commissions'},'inventory':{'supplier':'suppliers','unit':'units','minimum':'minimum'}}
def kind(s):
    return s.template_key[7:] if s.template_key.startswith('preset:') else ''

def prefs(b,key):
    return (b.module_preferences or {}).get('_layouts',{}).get(key,{})

def names(b):
    from .navigation import all_choices
    return {**{k:x[0] for k,x in {**CORE,**CATALOG}.items()},**{k:l for k,l,_ in all_choices(b)}}

def rows(b,key):
    if key not in names(b):raise ValueError('Неизвестный раздел.')
    if key.startswith('custom_') and key!='custom_tasks':
        s=section_for(b,key,enabled=False)
        return [dict(code=f.code,name=f.name,visible=f.visible,required=f.required,fixed=False,computed=f.kind=='formula') for f in s.fields.filter(archived=False)]
    cfg=prefs(b,key).get('fields',{})
    return [dict(code=k,name=cfg.get(k,{}).get('label',v),visible=cfg.get(k,{}).get('visible',True),required=cfg.get(k,{}).get('required',k in ('new_client','new_client_name') and bool(b.module_preferences.get('clients',True))),fixed=k not in OPTIONAL[key],computed=False) for k,v in sorted(BASE.get(key,{}).items(),key=lambda i:cfg.get(i[0],{}).get('pos',999))]

def apply(b,key,title,values):
    title=title.strip()
    if not title or len(title)>80:raise ValueError('Название раздела должно содержать от 1 до 80 символов.')
    if any(k!=key and v.casefold()==title.casefold() for k,v in names(b).items()) and title!=names(b)[key]:
        raise ValueError('Название уже используется.')
    fields=rows(b,key)
    if set(values)!={f['code'] for f in fields}:raise ValueError('Состав полей изменился. Обновите страницу.')
    cfg={}
    for f in fields:
        k=f['code']; v=values[k]; label=v['label'].strip()
        if not label or len(label)>80 or label.casefold() in {x['label'].casefold() for x in cfg.values()}:raise ValueError('Укажите разные непустые названия полей до 80 символов.')
        visible=f['fixed'] or bool(v['visible'])
        required=not f['fixed'] and not f['computed'] and bool(v['required'])
        if required and not visible:raise ValueError('Обязательное поле нельзя скрывать.')
        cfg[k]=dict(label=label,visible=visible,required=required,pos=forms.IntegerField(min_value=0,max_value=999).clean(v['pos']))
    if key.startswith('custom_') and key!='custom_tasks':
        s=section_for(b,key,enabled=False)
        s.name=title;s.save(update_fields=['name'])
        for k,v in cfg.items():
            s.fields.filter(code=k).update(name=v['label'],visible=v['visible'],required=v['required'],position=v['pos'])
    else:
        b.module_preferences.setdefault('_layouts',{})[key]=dict(label=title,fields=cfg)
        b.save(update_fields=['module_preferences'])

def tune(form,b,key):
    cfg=prefs(b,key).get('fields',{})
    for k,flag in GATES.get(key,{}).items():
        if k in form.fields and not feature_enabled(b,'bookings' if k=='deposit' else key,flag) and not (k=='deposit' and feature_enabled(b,'online','deposit')):
            form.fields.pop(k)
    for k,opt in cfg.items():
        if k not in form.fields:continue
        if k in OPTIONAL.get(key,()) and not opt['visible']:form.fields.pop(k);continue
        form.fields[k].label=opt['label']
        if opt['required']:form.fields[k].required=True
    if cfg:form.order_fields(sorted(form.fields,key=lambda x:cfg.get(x,{}).get('pos',999)))
    return form

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def layout(request):
    b=active_business(request)
    if not b or not b.setup_completed:return redirect('/')
    key=(request.POST or request.GET).get('section','clients')
    if key not in names(b):return redirect('module_settings')
    error=''
    if request.method=='POST':
        try:
            with transaction.atomic():
                b=lock(b)
                values={k[6:]:dict(label=request.POST[k],visible='show_'+k[6:] in request.POST,required='need_'+k[6:] in request.POST,pos=request.POST.get('pos_'+k[6:])) for k in request.POST if k.startswith('label_')}
                apply(b,key,request.POST.get('title',''),values)
            return redirect(request.path+'?section='+key+'&saved=1')
        except (ValueError,forms.ValidationError) as e:error=str(e)
    return render(request,'layout40.html',dict(options=names(b),key=key,title=names(b)[key],fields=rows(b,key),error=error))

def workspace(b,s,matching,fields,page):
    key=kind(s)
    mode,unit,focus,metric,label,operation=VIEWS[key]
    from .navigation import available
    active_keys={k for k,_,_ in available(b)}
    links={'client':'clients','staff':'staff','product':'inventory','order':'workorders'}
    shown={f.code:f for f in fields if f.visible and (f.kind not in links or links[f.kind] in active_keys)}
    today=timezone.localdate()
    stages={st.pk:dict(id=st.pk,code=st.stage_key,name=st.name,closed=st.closed,archived=st.archived,count=0,cards=[],total=Decimal(0)) for st in s.statuses.all()}
    stages[None]=dict(name='Без этапа',count=0,cards=[],total=Decimal(0))
    active=late=urgent=0
    amount=Decimal(0)
    for r,c in matching:
        bucket=stages.get(r.status_id,stages[None]);bucket['count']+=1
        if not bucket.get('closed'):
            active+=1
            late+=int(bool(r.due and r.due<today))
            urgent+=int(c.get('priority') in ('Срочный','Высокий'))
        if metric in shown and shown[metric].kind in ('number','formula','money') and c.get(metric):
            amount+=Decimal(c[metric]);bucket['total']+=Decimal(c[metric])
    cards=[]
    for r,c in page:
        bucket=stages.get(r.status_id,stages[None])
        card=dict(r=r,stage=bucket['name'],late=bool(r.due and r.due<today and not bucket.get('closed')),
            primary=c.get(focus) if focus in shown else '',value=c.get(metric) if metric in shown else '',
            details=[(f.name,c[k]) for k,f in shown.items() if k not in (metric,focus) and c.get(k)])
        if "order" in shown and shown["order"].kind=="order" and str(r.values.get("order")).isdigit():card["order_id"]=r.values["order"]
        if key=='properties' and 'area' in shown and c.get('area') and Decimal(c['area'])>0 and card['value']:
            card['details'].append(('Цена за м²',round(Decimal(c['price'])/Decimal(c['area']),2)))
        if mode=='agenda':card['date']=card['primary'] or str(r.due or 'Без даты')
        bucket['cards'].append(card);cards.append(card)
    if mode=='agenda':cards.sort(key=lambda card:card['date'])
    stats=[('Всего',len(matching)),('В работе',active),('Срок прошёл',late)]
    numeric=metric in shown and shown[metric].kind in ('number','formula','money')
    if numeric:stats.append((label,amount))
    if key in ('jobs','support'):stats.append(('Срочные',urgent))
    if key=='leads':
        won=next((v for v in stages.values() if v.get('code')=='leads:3'),None)
        if won:stats.append(('Конверсия',str(round(100*won['count']/max(1,len(matching)),1))+' %'))
    return dict(kind=key,mode=mode,unit=unit,focus=shown[focus].name if focus in shown else '',metric=shown[metric].name if metric in shown else '',operation=operation,
        stats=stats,stages=[x for x in stages.values() if x['count'] or x.get('id') and not x['archived']],cards=cards,numeric=numeric)

def finance_panels(b,context):
    from django.db.models import Q,Sum
    from . import models as m
    from .client_balances import outstanding_totals
    from .adaptive import enabled
    if not b:return context
    from .modules import module_rows
    from .adaptive import mode
    active={x['key'] for x in module_rows(b) if x['selected']}|{k for k in CORE if enabled(b,k)}
    sources={'sales':'sales','orders':'workorders','bookings':'bookings','groups':'groups','repair':'orders','visits':'visits','rental':'hourly','passes':'passes','gifts':'loyalty','expenses':'finance','payroll':'payroll','procurement':'stockdocs'}
    context['source_keys']={k for k,v in sources.items() if v in active or context['source']==k}
    context['extra_sources']=[x for x in context['extra_sources'] if x[0] in context['source_keys']]
    context.update(adaptive_active=active,contact_filter=mode(b)!='off')
    if feature_enabled(b,'finance','payment_types'):
        totals={}
        for model,scope in [
            (m.BookingPayment,Q(booking__business=b)),(m.RetailPayment,Q(receipt__business=b)),
            (m.PassPayment,Q(subscription__business=b)),(m.RepairPayment,Q(order__business=b)),
            (m.VisitRentalPayment,Q(visit__business=b)|Q(rental__business=b))]:
            for row in model.objects.filter(scope,day__range=(context['start'],context['end'])).values('method').annotate(amount=Sum('amount')):
                name=dict(m.PAYMENT_METHODS).get(row['method'],'Прочее')
                totals[name]=totals.get(name,0)+row['amount']
        context['methods40']=totals
        context['show_methods40']=True
    if feature_enabled(b,'finance','debts') and enabled(b,'clients'):
        context['debts40']=[]
        context['show_debts40']=True
        totals=outstanding_totals(b,b.clients.all())
        ranked=sorted(((pk,v[0]) for pk,v in totals.items() if v[0]>0),key=lambda pair:(-pair[1],pair[0]))
        context['debts40_count']=len(ranked)
        context['debts40_total']=sum(v for _,v in ranked)
        people=b.clients.in_bulk(pk for pk,_ in ranked[:50])
        context['debts40']=[(people[pk],amount) for pk,amount in ranked[:50] if pk in people]
    return context

def field_match(b,key,value):
    from .control_commands import normalize
    from .business_presets import TABLES
    aliases={k:{v} for k,v in BASE.get(key,{}).items()}
    if key.startswith('custom_') and key!='custom_tasks':
        spec=TABLES.get(kind(section_for(b,key,enabled=False)),{})
        aliases={f['code']:{f['name']} for f in spec.get('fields',[])}
    matches=[r for r in rows(b,key) if normalize(value) in {normalize(x) for x in {r['code'],r['name']}|aliases.get(r['code'],set())}]
    if len(matches)!=1:raise ValueError('Не удалось выбрать поле. Уточните название в «Разделы и поля».')
    return matches[0]

def change_layout(b,a):
    from .control_commands import lookup
    key=lookup(b,a['name'])
    if key not in names(b):raise ValueError('Сначала подключите раздел.')
    title=names(b)[key]
    values={f['code']:dict(label=f['name'],visible=f['visible'],required=f['required'],pos=i) for i,f in enumerate(rows(b,key),1)}
    if a['op']=='rename':title=a['value']
    else:
        row=field_match(b,key,a['field'])
        if a['change'] in ('show','required'):
            from .adaptive import mode,enabled,LINKS
            if key in ('workorders','bookings') and row['code'] in ('new_client','new_client_name','new_client_phone') and mode(b)=='off':
                raise ValueError('Сначала включите простой ввод имени или клиентскую базу.')
            dep='staff' if key=='workorders' and row['code']=='staff' else None
            if key.startswith('custom_') and key!='custom_tasks':
                dep=LINKS.get(section_for(b,key,enabled=False).fields.get(code=row['code']).kind)
            if dep and not enabled(b,dep):raise ValueError('Сначала включите раздел «'+names(b)[dep]+'».')
        change=a['change']
        if row['fixed'] and change!='label':raise ValueError('Системное поле защищено.')
        v=values[row['code']]
        if change=='label':v['label']=a['value']
        elif change=='hide':v.update(required=False,visible=False)
        elif change=='show':v['visible']=True
        elif change=='required' and not row['computed']:v.update(required=True,visible=True)
        elif change=='optional':v['required']=False
        else:raise ValueError('Действие для этого поля недоступно.')
    apply(b,key,title,values)
