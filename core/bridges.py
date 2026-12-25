"""Explicit, once-per-card transfers to native CRM operations."""
from decimal import Decimal, InvalidOperation
from uuid import uuid4
from django import forms
from django.core import signing
from django.db import transaction
from django.utils import timezone
from . import models as m
from .constructor import lock, section_for, display_value, audit, LINKS
from .ai_requirements import require, ModuleRequired
from .ai_configuration import catalog

MODES={
    '':('Справочник без проводок','',''),
    'order':('Создать заказ без оплаты','workorders','amount client staff'),
    'expense':('Записать расход сегодня','finance','amount'),
    'task':('Поставить задачу','custom_tasks','staff'),
    'sale':('Продать за наличные с полной оплатой','sales','product units amount client'),
    'purchase':('Оформить закупку без оплаты','stockdocs','product units amount'),
    'production':('Выпустить продукцию из одного материала','stockdocs','product units material used'),
}
LABELS=dict(amount='Сумма или цена единицы для продажи и закупки',client='Клиент',staff='Сотрудник',
            product='Товар или готовая продукция',units='Количество единиц',material='Материал',used='Расход материала')
NUM=('formula','number','money')

def rule(b,s):
    explicit=(b.module_preferences or {}).get('_links',{})
    if s.nav_key in explicit:return explicit[s.nav_key]
    from .navigation import available
    active={k for k,_,_ in available(b)}
    specs={'leads':'budget','estimate':'total','sites':'budget','properties':'price','courses':'price'}
    key=s.template_key[7:] if s.template_key.startswith('preset:') else ''
    fields={f.code for f in s.fields.filter(archived=False,visible=True)}
    if key in specs and 'workorders' in active and specs[key] in fields:
        cfg=dict(mode='order',amount=specs[key])
        if 'clients' in active and 'client' in fields:cfg['client']='client'
        if 'staff' in active and 'staff' in fields:cfg['staff']='staff'
        return cfg
    if key=='production_plan' and 'stockdocs' in active and {'product','quantity','material','used'}<=fields:
        return dict(mode='production',product='product',units='quantity',material='material',used='used')
    return {}

def mapping(b,s,data=None):
    form=forms.Form(data,initial=rule(b,s),auto_id='bridge_%s')
    form.fields['mode']=forms.ChoiceField(label='Действие',required=False,choices=[(k,v[0]) for k,v in MODES.items()])
    fields=list(s.fields.filter(archived=False))
    for k,label in LABELS.items():
        kinds=('product',) if k=='material' else (k,) if k in LINKS else NUM
        form.fields[k]=forms.ChoiceField(label=label,required=False,choices=[('','—')]+[(f.code,f.name) for f in fields if f.kind in kinds])
    return form

def validate(b,s,data):
    mode=data.get('mode','')
    if mode not in MODES: raise ValueError('Неизвестная операция.')
    keys=MODES[mode][2].split()
    values={'mode':mode,**{k:data.get(k,'') for k in keys}}
    form=mapping(b,s,values)
    if not form.is_valid(): raise ValueError('Проверьте типы и доступность полей в настройках связи.')
    for k in keys:
        if not values[k] and k not in ('client','staff'): raise ValueError('Выберите поле «'+LABELS[k]+'».')
    return values

def configure(b,s,data):
    config=validate(b,s,data)
    prefs=dict(b.module_preferences or {})
    prefs.setdefault('_links',{})[s.nav_key]=config
    b.module_preferences=prefs
    b.save(update_fields=['module_preferences'])

def prepare(b,r):
    s=r.section
    config=validate(b,s,rule(b,s))
    mode=config.pop('mode')
    if not mode: raise ValueError('Связь отключена.')
    label,module,_=MODES[mode]
    require(b,module,*[k+'s' if k=='client' else k for k in ('staff','client') if config.get(k)])
    fields={f.code:f for f in s.fields.filter(archived=False)}
    args={}
    lines=[r.title]
    for k,code in config.items():
        if not code: continue
        f=fields[code]
        if f.kind in LINKS:
            if k in ('staff','client') and not r.values.get(code) and s.nav_key not in b.module_preferences.get('_links',{}):continue
            obj=LINKS[f.kind].objects.filter(business=b,pk=r.values.get(code)).first()
            if not obj: raise ValueError('Заполните поле «'+f.name+'».')
            value=obj
            shown=f'{obj.name} №{obj.pk}'
            if f.kind=='product': shown+=f' · остаток {obj.quantity} · себестоимость {obj.cost} ₽'
        else:
            try: value=Decimal(display_value(f,r,list(fields.values())))
            except InvalidOperation: raise ValueError('Заполните поле «'+f.name+'».')
            if not value.is_finite() or not 0<value<=Decimal('99999999.99') or value!=round(value,2):
                raise ValueError('Нужно положительное число до 99 999 999,99 с точностью до сотых.')
            if k!='amount':
                if value!=int(value): raise ValueError('Количество должно быть целым.')
                value=int(value)
            shown=str(value)+(' ₽' if k=='amount' else '')
        args[k]=value
        lines.append(f'{f.name} · {shown}')
    if mode in ('sale','purchase'):
        total=args['amount']*args['units']
        if total>Decimal('99999999.99'): raise ValueError('Сумма слишком велика.')
        if mode=='sale' and args.get('client'):
            from .modules import core_enabled
            from .retail import enabled
            if enabled(b,'loyalty') and core_enabled(b,'clients'):
                discount=m.LoyaltyAccount.objects.filter(client=args['client']).values_list('discount',flat=True).first() or 0
                total-=(total*discount/100).quantize(Decimal('.01'))
        lines.append(f'Итого {total} ₽')
    if mode in ('task','order'): lines.append('Срок · '+str(r.due or (timezone.localdate() if mode=='task' else 'без срока')))
    snapshot=[b.pk,r.pk,str(r.updated_at),mode,config,lines,str(timezone.localdate())]
    return mode,label,args,snapshot

def previous(b,r):
    return m.Operation.objects.filter(business=b,record=r,key__in=[f'order:{r.pk}',f'link:{r.pk}']).first()

def preview(b,r):
    if not r: return
    old=previous(b,r)
    if old: return dict(done=old)
    if not rule(b,r.section).get('mode'): return
    try:
        mode,label,args,snapshot=prepare(b,r)
        return dict(label=label,lines=snapshot[-2],token=signing.dumps(snapshot,salt='slotix.card'))
    except ModuleRequired as exc:
        items=catalog(b)
        return dict(error='Включите модули — '+', '.join(items[k]['label'] for k in exc.keys))
    except ValueError as exc: return dict(error=str(exc))

@transaction.atomic
def execute(b,key,pk,token):
    b=lock(b)
    s=section_for(b,key)
    r=s.records.select_for_update().filter(pk=pk,archived=False).first()
    if not r or previous(b,r): raise ValueError('Запись недоступна или уже обработана.')
    mode,label,d,snapshot=prepare(b,r)
    try: valid=signing.loads(token,salt='slotix.card',max_age=600)==snapshot
    except signing.BadSignature: valid=False
    if not valid: raise ValueError('Обновите карточку и проверьте данные ещё раз.')
    op=m.Operation(business=b,record=r,action='order' if mode=='order' else 'link_'+mode,title=label,
        key=('order:' if mode=='order' else 'link:')+str(pk),data={'summary':' · '.join(snapshot[-2])})
    if mode=='order':
        op.order=b.workorders.create(title=r.title,client=d.get('client'),staff=d.get('staff'),price=d['amount'],deadline=r.due)
    elif mode=='expense':
        op.expense=b.expenses.create(title=r.title[:150],amount=d['amount'],day=timezone.localdate())
    elif mode=='task':
        task=m.CustomTask.objects.create(record=r,business=b,staff=d.get('staff'),title=r.title,due=r.due or timezone.localdate())
        op.data['task']=task.pk
    elif mode=='sale':
        from .retail import create_receipt
        uid=str(uuid4())
        create_receipt(b,[(d['product'].pk,d['units'],d['amount'])],d.get('client'),Decimal(0),'cash',uid,full=True)
        op.receipt=m.RetailReceipt.objects.get(business=b,token=uid)
    else:
        from .stock_documents import post_document
        doc=b.stock_documents.create(kind=mode,title=r.title)
        doc.lines.create(product=d['product'],quantity=d['units'],direction='in',unit_cost=d.get('amount',0))
        if mode=='production': doc.lines.create(product=d['material'],quantity=d['used'],direction='out',unit_cost=0)
        post_document(b,doc.pk)
        op.data['document']=doc.pk
    op.save()
    audit(s,'transfer',r,label)
    return op
