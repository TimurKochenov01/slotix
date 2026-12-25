"""Explicit, tenant-scoped tools. No arbitrary ORM or SQL supplied by the model."""
from decimal import Decimal
from uuid import uuid4
from django.db import transaction
from django.db.models import F
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.utils import timezone
from . import models as m
from .modules import CORE, core_enabled, module_rows

# module, model, readable fields, writable fields (empty means read only)
SPECS = {
 'clients': ('clients',m.Client,'name phone telegram notes','name phone telegram notes'),
 'services': ('services',m.Service,'name description price duration active','name description price duration active'),
 'staff': ('staff',m.Staff,'name active','name active'),
 'stock': ('inventory',m.StockProduct,'name quantity cost retail_price minimum','name cost retail_price minimum'),
 'rooms': ('rooms',m.Room,'name capacity equipment','name capacity equipment'),
 'vehicles': ('vehicles',m.Vehicle,'name client_id vin plate mileage','name client_id vin plate mileage'),
 'projects': ('projects',m.Project,'name order_id deadline stage','name order_id deadline stage'),
 'passes': ('passes',m.ClientPass,'name client_id remaining price visit_value day expiry frozen',''),
 'bookings': ('bookings',m.Booking,'client_id service_id staff_id start end status price',''),
 'orders': ('workorders',m.WorkOrder,'title client_id client_name price paid status day deadline',''),
 'repairs': ('orders',m.RepairOrder,'title vehicle_id staff_id labor status day deadline',''),
 'visits': ('visits',m.FieldVisit,'name client_id staff_id address start end price travel cost status',''),
 'rentals': ('hourly',m.RentalSession,'room_id client_id rate started ended amount',''),
 'reservations': ('hourly',m.RentalReservation,'room_id client_id rate start end status session_id',''),
 'groups': ('groups',m.GroupSession,'name trainer_id room_id start end capacity price status',''),
 'payroll': ('payroll',m.PayrollAccrual,'staff_id month kind amount paid rate',''),
 'sales': ('sales',m.RetailReceipt,'client_id returned_on',''),
 'expenses': ('finance',m.Expense,'title day amount planned',''),
 'gifts': ('loyalty',m.GiftCertificate,'client_id code nominal balance expires',''),
 'loyalty': ('loyalty',m.LoyaltyAccount,'client_id discount balance',''),
}
def enabled(b,k):
    return core_enabled(b,k) if k in CORE else any(r['key']==k and r['selected'] and r['ready'] for r in module_rows(b))
def spec(b,key):
    if key not in SPECS or not enabled(b,SPECS[key][0]): raise ValueError('Раздел недоступен.')
    module,model,read,write=SPECS[key]
    from .system40 import GATES
    from .modules import feature_enabled
    for field,flag in GATES.get(module,{}).items():
        if field in read.split():continue
        if feature_enabled(b,'bookings' if field=='deposit' else module,flag):
            name='supplier_id' if field=='supplier' else field
            read+=' '+name
            write+=' '+name
    if key=='orders':
        from .adaptive import contact
        if not contact(b,module):read=' '.join(k for k in read.split() if k not in ('client_id','client_name'))
    return module,model,read,write
def qs(b,key):
    _,model,_,_=spec(b,key)
    return model.objects.filter(client__business=b) if key=='loyalty' else model.objects.filter(business=b)
def obj(b,key,pk):
    result=qs(b,key).select_for_update().filter(pk=pk).first()
    if result is None: raise ValueError('Объект не найден в этой CRM.')
    return result
def describe(b):
    return {k:dict(zip(('read','write'),spec(b,k)[2:])) for k,(module,model,r,w) in SPECS.items() if enabled(b,module)}
def row(o,fields):
    result={'id':o.pk,**{f:str(getattr(o,f)) for f in fields.split()}}
    if isinstance(o,(m.ClientPass,m.FieldVisit,m.RentalSession,m.RepairOrder)):
        amount=(o.price if isinstance(o,m.ClientPass) else o.amount if isinstance(o,m.RentalSession) else o.total)
        received=sum((p.amount for p in o.payments.all()),Decimal(0))
        if isinstance(o,m.RentalSession) and not o.ended:
            from .visits_rental import rental_amount
            result['estimated_amount']=str(rental_amount(o,timezone.now()))
        result.update(paid=str(received),debt=str(max(Decimal(0),amount-received)) if getattr(o,'status',None)!='cancelled' else '0')
    return result
@transaction.atomic
def execute(b,action,a):
    b=m.Business.objects.select_for_update().get(pk=b.pk,owner_id=b.owner_id)
    from . import ai_bookings
    if action in ai_bookings.ACTIONS: return ai_bookings.execute(b,action,a)
    if action=='records':
        key=a['entity']; _,_,fields,_=spec(b,key); q=qs(b,key)
        filters=a.get('filters',{})
        if key=='bookings':
            from .ai_bookings import filter_bookings, booking_result
            q=filter_bookings(q,filters,a.get('search'))
            return {'count':q.count(),'rows':[booking_result(o) for o in q.select_related('client','service','staff').order_by('-start','-pk')[:50]]}
        for k,v in filters.items():
            if k not in fields.split()+['id']: raise ValueError('Недоступный фильтр.')
            q=q.filter(**{k:v})
        if a.get('search'):
            field=next((f for f in ('name','title','client_name') if f in fields.split()),None)
            if not field: raise ValueError('Используйте точный фильтр.')
            q=q.filter(**{field+'__icontains':str(a['search'])})
        return {'count':q.count(),'rows':[row(o,fields) for o in q.order_by('-pk')[:50]]}
    if action=='product_report':
        spec(b,'sales'); spec(b,'stock')
        name=a.get('name')
        if a.get('id'):
            p=obj(b,'stock',a['id'])
        else:
            if not isinstance(name,str) or not name.strip(): raise ValueError('Укажите название товара.')
            matches=list(qs(b,'stock').filter(name__iexact=name.strip())[:2])
            if len(matches)!=1: raise ValueError('Уточните точное название или ID товара.')
            p=matches[0]
        from datetime import date
        lines=m.RetailSale.objects.filter(business=b,product=p,returned=False,receipt__business=b,receipt__returned_on__isnull=True)
        if a.get('start'): lines=lines.filter(receipt__day__gte=date.fromisoformat(a['start']))
        if a.get('end'): lines=lines.filter(receipt__day__lte=date.fromisoformat(a['end']))
        from django.db.models import Sum, F, DecimalField, ExpressionWrapper
        totals=lines.aggregate(sold=Sum('quantity'),gross=Sum(ExpressionWrapper(F('quantity')*F('price'),output_field=DecimalField())),cost=Sum(ExpressionWrapper(F('quantity')*F('unit_cost'),output_field=DecimalField())))
        gross=totals['gross'] or Decimal(0); cost=totals['cost'] or Decimal(0)
        paid=Decimal(0); debt=Decimal(0); net=Decimal(0); mixed=0
        receipts=qs(b,'sales').filter(pk__in=lines.values('receipt_id')).prefetch_related('lines','payments')
        for r in receipts:
            if any(l.product_id!=p.pk for l in r.lines.all()):
                mixed+=1; continue
            net+=r.total; paid+=r.paid; debt+=r.debt
        result={'name':p.name,'sold':totals['sold'] or 0,'gross':str(gross),'cost_of_sales':str(cost),'gross_profit_before_discounts':str(gross-cost),'quantity':p.quantity,'mixed_receipts':mixed,'note':'Продажи без возвратов, оплаты за всё время по выбранным чекам; остаток текущий.'}
        if not mixed: result.update(net_sales=str(net),gross_profit=str(net-cost),paid=str(paid),debt=str(debt))
        else: result['note']+=' В смешанных чеках оплаты, скидки и долг не распределены по товарам; точные суммы по товару недоступны.'
        return result
    if not b.access_active: raise ValueError('Подписка неактивна.')
    if action in ('record_create','record_update','record_delete'):
        key=a['entity']; _,model,fields,w=spec(b,key)
        if not w: raise ValueError('Изменение этого раздела требует специального инструмента.')
        o=model(business=b) if action=='record_create' else obj(b,key,a['id'])
        if action=='record_delete':
            if key=='stock' and o.quantity:
                raise ValueError('Товар имеет ненулевой остаток. Удаление запрещено.')
            collector=Collector(using=o._state.db or 'default')
            try:
                collector.collect([o])
            except (ProtectedError, RestrictedError) as exc:
                raise ValueError('Удаление запрещено: есть защищённые связанные записи (например, продажи или материалы).') from exc
            # Django can schedule empty related querysets for fast deletion or SET_NULL.
            # Only actual related rows are a reason to block deletion.
            related={model._meta.verbose_name for model, rows in collector.data.items() if any(item != o for item in rows)}
            related.update(q.model._meta.verbose_name for q in collector.fast_deletes if q.exists())
            for (field, value), batches in collector.field_updates.items():
                if any(batch.exists() if hasattr(batch,'exists') else bool(batch) for batch in batches):
                    related.add(field.model._meta.verbose_name)
            if related:
                raise ValueError('Удаление запрещено: связанные записи — '+', '.join(sorted(map(str,related)))+'. История сохранена.')
            try:
                o.delete()
            except (ProtectedError, RestrictedError) as exc:
                raise ValueError('Удаление запрещено: появились связанные записи.') from exc
            return 'Удалено.'
        values=a.get('values',{})
        if isinstance(values,dict):
            from .system40 import field_match,BASE
            module=SPECS[key][0]
            if module in BASE:
                values={k if k in w.split() else field_match(b,module,k)['code']:v for k,v in values.items()}
                if 'supplier' in values:values['supplier_id']=values.pop('supplier')
                if values.get('supplier_id') and not b.suppliers.filter(pk=values['supplier_id']).exists():
                    raise ValueError('Поставщик не найден в этой CRM.')
                for field,opts in b.module_preferences.get('_layouts',{}).get(module,{}).get('fields',{}).items():
                    if opts['required'] and field in w.split() and not values.get(field,getattr(o,field,None)):
                        raise ValueError('Заполните поле «'+opts['label']+'».')
        if not values or set(values)-set(w.split()): raise ValueError('Недопустимые поля.')
        for k,v in values.items():
            if k in ('client_id','order_id'): obj(b,{'client_id':'clients','order_id':'orders'}[k],v)
            setattr(o,k,v)
        o.full_clean()
        if key=='services' and o.deposit>o.price:raise ValueError('Предоплата превышает стоимость услуги.')
        o.save()
        return row(o,fields)
    if action=='stock_move':
        p=obj(b,'stock',a['id']); d=a['delta']
        if type(d) is not int or not d or abs(d)>1000000 or not 0<=p.quantity+d<=2147483647: raise ValueError('Некорректное количество.')
        if not m.StockProduct.objects.filter(pk=p.pk,quantity=p.quantity).update(quantity=F('quantity')+d): raise ValueError('Остаток изменился, повторите запрос.')
        previous=p.quantity
        m.StockMovement.objects.create(product=p,delta=d); p.refresh_from_db(); return {**row(p,SPECS['stock'][2]),'previous_quantity':previous,'delta':d}
    if action=='sale_create':
        from .retail import create_receipt, money
        spec(b,'sales'); spec(b,'stock'); rows=[]
        for line in a['items']:
            p=obj(b,'stock',line['id']); qty=line['quantity']
            if type(qty) is not int or not 1<=qty<=1000000: raise ValueError('Некорректное количество.')
            rows.append((p.pk,qty,money.clean(line.get('price',p.retail_price))))
        if not rows or len(rows)>50: raise ValueError('Укажите товары.')
        c=obj(b,'clients',a['client_id']) if a.get('client_id') else None
        key=uuid4(); create_receipt(b,rows,c,money.clean(a.get('paid',0)),a.get('method','cash'),key,full=a.get('full') is True)
        r=m.RetailReceipt.objects.get(business=b,token=key); return {'id':r.pk,'paid':str(r.paid),'debt':str(r.debt)}
    if action=='client_sale_pay':
        from .retail import change_receipt, money, methods
        c=obj(b,'clients',a['client_id'])
        amount=money.clean(a['amount']); method=a['method']
        if amount<=0 or method not in methods: raise ValueError('Укажите сумму и способ оплаты.')
        receipts=list(qs(b,'sales').select_for_update().filter(client=c,returned_on__isnull=True,rental__isnull=True).order_by('day','pk'))
        debts=[(r,r.debt) for r in receipts if r.debt>0]
        total=sum((d for r,d in debts),Decimal('0'))
        if amount>total: raise ValueError('Сумма превышает задолженность по розничным продажам.')
        remaining=amount
        for r,debt in debts:
            if not remaining: break
            part=min(remaining,debt)
            change_receipt(b,r.pk,'pay',part,method,uuid4())
            remaining-=part
        return {'id':c.pk,'name':c.name,'amount':str(amount),'debt':str(total-amount)}
    if action=='sale_pay':
        from .retail import change_receipt,money
        r=obj(b,'sales',a['id']); change_receipt(b,r.pk,'pay',money.clean(a['amount']),a['method'],uuid4()); r.refresh_from_db(); return {'id':r.pk,'paid':str(r.paid),'debt':str(r.debt)}
    raise ValueError('Инструмент не реализован.')

def finance(b,a):
    if not enabled(b,'finance'): raise ValueError('Финансы отключены.')
    from .analytics import analytics_context
    from datetime import date
    params={k:str(v) for k,v in a.items() if k in ('period','start','end','source','status','client')}
    params.setdefault('period','month')
    if params['period']=='custom':
        start=date.fromisoformat(params['start']); end=date.fromisoformat(params['end'])
        if not 0 <= (end-start).days <=365: raise ValueError('Некорректный период.')
    c=analytics_context(b,params)
    keys=['start','end','revenue','expected','spent','profit','cash_expenses','cash_balance','debt','completed_value']
    if enabled(b,'payroll') or c['payroll_spent'] or c['payroll_debt']:
        keys.extend(['payroll_debt','payroll_spent'])
    if enabled(b,'stockdocs') or c['purchase_paid'] or c['purchase_value'] or c['supplier_debt']:
        keys.extend(['purchase_paid','purchase_value','supplier_debt'])
    keys.append('other_spent')
    result={k:str(c[k]) for k in keys if c[k] is not None}
    if enabled(b,'workorders'):
        from .models import WorkOrder
        from django.db.models import Sum,F
        qs=WorkOrder.objects.filter(business=b).exclude(status='cancelled')
        result['order_outstanding']=str(qs.aggregate(value=Sum(F('price')-F('paid')))['value'] or 0)
    result['note']='Долг — по завершённым операциям. Ожидаемые поступления — неоплаченный остаток за выбранный период. Остаток по всем заказам — текущий, вне зависимости от периода. Оплаты заказов из старых версий без журнала учитываются по прежней дате заказа или завершения.'
    return result
