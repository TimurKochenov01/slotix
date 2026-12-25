from datetime import datetime
from decimal import Decimal, InvalidOperation
from django.urls import reverse
from .ai_agent import FIELDS, LABELS

MONEY=set('cash_expenses payroll_spent other_spent purchase_paid purchase_value supplier_debt order_outstanding price cost retail_price paid debt amount revenue profit spent cash_balance payroll_debt gross net_sales gross_profit cost_of_sales gross_profit_before_discounts expected completed_value period_paid all_paid session_paid'.split())

def fmt(k,v):
    if v is None or v in ('','None'): return '—'
    if v is True or v=='True': return 'Да'
    if v is False or v=='False': return 'Нет'
    if k in MONEY:
        try: return f'{Decimal(str(v)):,.2f}'.replace(',', ' ').replace('.', ',').removesuffix(',00')+' ₽'
        except (InvalidOperation, ValueError): pass
    if k in ('start','end','day','session_day'):
        try: return datetime.fromisoformat(str(v)).strftime('%d.%m.%Y %H:%M' if 'T' in str(v) else '%d.%m.%Y')
        except ValueError: pass
    if k=='duration': return str(v)+' мин'
    if isinstance(v,list): return ', '.join(map(str,v))
    return str(v)

def cards(results):
    output=[]
    for entry in results:
        data=entry.get('result'); action=entry.get('action'); args=entry.get('args',{})
        if not isinstance(data,dict): continue
        rows=data.get('rows',[data]); rows=rows if isinstance(rows,list) else []
        group={'title':LABELS.get(action,{'schedule_report':'Аналитика расписания','booking_payment_history':'История платежей','booking_finance':'Финансы услуг','booking_slots':'Свободное время','booking_list':'Записи','records':'Результаты поиска','finance_report':'Финансовый отчёт','product_report':'Отчёт по товару','staff_schedule_get':'График сотрудника'}.get(action,'Результат')), 'count':data.get('count',len(rows)), 'rows':[]}
        if action=='group_payment_history':
            summary={'title':'Итоги оплат','count':1,'rows':[{'title':data.get('group_name','Групповые занятия'),'status':'','fields':[{'label':FIELDS.get(k,k),'value':fmt(k,data[k])} for k in ('client','session_day','payment_scope','count','period_paid','all_paid','session_paid','debt','note') if k in data],'slots':[],'url':''}]}
            output.append(summary)
            group['title']='Отдельные платежи'
        if action=='schedule_report':
            group['period']=fmt('start',data['start'])+(' — '+fmt('end',data['end']) if data['start']!=data['end'] else '')
            group['title']={'services':'Популярность услуг','days':'Динамика выручки','staff':'Рейтинг сотрудников' if data.get('sort') in ('revenue','done') else 'Загрузка сотрудников'}.get(data.get('mode'),'Аналитика расписания')
        for row in rows[:50]:
            if not isinstance(row,dict): continue
            booking=action in ('booking_list','booking_create','booking_update','booking_pay') or action=='records' and args.get('entity')=='bookings'
            item={'title':row.get('client') or row.get('name') or row.get('staff') or row.get('weekday') or row.get('title') or '', 'fields':[], 'slots':[], 'url':'','status':row.get('status','')}
            if action=='group_payment_history':
                item['title']=fmt('amount',row['amount'])
                item['subtitle']=fmt('day',row['day'])+' · '+row['method']
                item['fields']=[{'label':FIELDS[k],'value':fmt(k,row[k])} for k in ('client','group_name','session_day')]
                group['rows'].append(item)
                continue
            if action=='schedule_report':
                if row.get('load') is not None and data.get('sort')!='revenue': item['bar']=row['load']; item['bar_label']='Загрузка: '+str(row['load'])+'%'
                elif data.get('mode') in ('days','services') or data.get('sort')=='revenue':
                    peak=max((Decimal(str(x.get('revenue' if data.get('mode')=='days' or data.get('sort')=='revenue' else 'done',0))) for x in rows),default=Decimal(0))
                    value=Decimal(str(row.get('revenue' if data.get('mode')=='days' or data.get('sort')=='revenue' else 'done',0)))
                    item['bar']=float(100*value/peak) if peak>0 else 0
                    item['bar_label']='Выручка: '+fmt('revenue',value) if data.get('mode')=='days' or data.get('sort')=='revenue' else 'Выполнено: '+str(value)
            if booking and row.get('id'): item['url']=reverse('booking_edit',args=[row['id']]); item['prompt']='Выбрать запись с ID '+str(row['id'])
            for k,v in row.items():
                if k in ('id','rows','slots','status') or isinstance(v,dict) or v is None or v=='': continue
                if k in ('client','name','staff','weekday','title') and v==item['title']: continue
                item['fields'].append({'label':('Долг по завершённым операциям' if k=='debt' and action=='finance_report' else FIELDS.get(k,{'expected':'Ожидаемая выручка','cash_expenses':'Оплаченные расходы','completed_value':'Выполненные услуги','payroll_spent':'Зарплата','other_spent':'Прочие расходы'}.get(k,k.replace('_',' ')))), 'value':fmt(k,v)})
            if booking and row.get('start') and row.get('end'):
                item['compact']=True
                item['subtitle']=f"{row.get('service','')} · {row.get('staff','')}"
                item['when']=fmt('start',row['start'])+'–'+datetime.fromisoformat(row['end']).strftime('%H:%M')
                item['price']=fmt('price',row.get('price'))
                item['fields']=[{'label':'Оплачено','value':fmt('paid',row.get('paid'))},{'label':'Задолженность','value':fmt('debt',row.get('debt'))}] if row.get('status')=='Завершена' else []
                if row.get('status')=='Завершена' and Decimal(str(row.get('debt',0)))>0:
                    from uuid import uuid4
                    item.update(pay_id=row['id'],pay_amount=row['debt'],pay_token=uuid4().hex)
            if action=='booking_slots':
                item['subtitle']=fmt('day',args.get('day'))+' · '+str(row.get('service',''))+' · '+str(row.get('duration',''))+' мин'
                item['fields']=[]
            for slot in row.get('slots',[]):
                item['slots'].append({'time':str(slot),'day':args.get('day'),'staff_id':row.get('id'),'service_id':args.get('service_id'),'service':row.get('service',''),'price':fmt('price',row.get('price')),'duration':row.get('duration'),'prompt':f"Запиши клиента на {args.get('day','')} в {slot} к сотруднику с ID {row.get('id')} на услугу с ID {args.get('service_id')}. Уточни имя клиента перед созданием записи."})
            group['rows'].append(item)
        output.append(group)
    return output
