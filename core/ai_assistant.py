import json, os, logging
from decimal import Decimal, InvalidOperation
from datetime import date
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.core.cache import cache
from django.db.models import Sum
from .models import Business, Client, WorkOrder, Expense, StockProduct, StockMovement
from .modules import core_enabled, module_rows
from .workorders import OrderForm
from .ai_configuration import catalog, describe, change

log = logging.getLogger(__name__)

def enabled(b, key):
    if key in ('clients','finance','bookings','services'): return core_enabled(b,key)
    return any(r['key']==key and r['selected'] for r in module_rows(b))

def execute(b, action, args):
    if action == "settings_list": return describe(b)
    if action == "settings_change": return change(b,args)
    modules={'client_add':'clients','order_add':'workorders','order_update':'workorders','expense_add':'finance','stock_list':'inventory','orders_list':'workorders','clients_list':'clients','finance':'finance'}
    if action not in modules or not enabled(b,modules[action]): raise ValueError('Функция недоступна в этой CRM.')
    if action in ('client_add','order_add','expense_add','order_update') and not b.access_active: raise ValueError('Подписка неактивна.')
    with transaction.atomic():
        b=Business.objects.select_for_update().get(pk=b.pk,owner_id=b.owner_id)
        if not enabled(b,modules[action]): raise ValueError('Модуль отключён.')
        if action=='client_add':
            name=str(args.get('name','')).strip()
            if not name or len(name)>120: raise ValueError('Укажите имя клиента.')
            if b.clients.filter(name__iexact=name).exists(): return 'Клиент уже существует.'
            obj=Client(business=b,name=name,phone=str(args.get('phone','')));obj.full_clean();obj.save();return f'Клиент #{obj.pk} создан: {obj.name}'
        if action=='order_add':
            from .adaptive import contact
            if args.get('client') and not contact(b,'workorders'):raise ValueError('Поле клиента отключено. Включите простой ввод или базу клиентов.')
            data={'new_client':args.get('client',''),'title':args.get('title',''),'price':args.get('price',''),'paid':args.get('paid',0),'day':str(timezone.localdate()),'deadline':args.get('deadline',''),'status':'work','notes':args.get('notes',''),'revisions':0}
            form=OrderForm(data,business=b)
            if not form.is_valid(): raise ValueError('; '.join(str(e) for errors in form.errors.values() for e in errors))
            obj=form.save(commit=False);obj.business=b;name=form.cleaned_data.get('new_client','').strip();obj.client_name=name
            if name and enabled(b,'clients'):
                matches=list(b.clients.filter(name__iexact=name)[:2])
                if len(matches)>1: raise ValueError('Несколько клиентов с таким именем. Уточните в CRM.')
                obj.client=matches[0] if matches else Client.objects.create(business=b,name=name)
            from .order_payments import save_order
            save_order(obj);return f'Заказ #{obj.pk} создан: {obj.title}. {("Клиент: "+obj.display_client+". ") if obj.display_client else ""}Стоимость: {obj.price} ₽, оплачено: {obj.paid} ₽. Срок: {obj.deadline or "не указан"}.'
        if action=='order_update':
            obj=b.workorders.filter(pk=args.get('id'),status__in=['new','work','review','changes','done']).first()
            if not obj: raise ValueError('Не нашёл заказ. Уточните, какой заказ изменить.')
            prefs=(b.module_preferences or {}).get('_features',{})
            fields=[]
            if 'deadline' in args:
                if not prefs.get('workorders.deadline',True): raise ValueError('Сроки отключены в настройках.')
                obj.deadline=date.fromisoformat(args['deadline']); fields.append('deadline')
                if obj.deadline<obj.day: raise ValueError('Срок не может быть раньше даты заказа.')
            if 'paid_add' in args:
                if 'paid_before' in args and obj.paid!=Decimal(args['paid_before']):raise ValueError('Оплата изменилась после предпросмотра. Повторите запрос.')
                if not prefs.get('workorders.payment',True): raise ValueError('Учёт оплаты отключён.')
                amount=Decimal(str(args['paid_add']))
                if not amount.is_finite() or amount<=0 or amount!=amount.quantize(Decimal('.01')) or obj.paid+amount>obj.price: raise ValueError('Уточните сумму оплаты: она должна быть положительной и не превышать остаток.')
                obj.paid+=amount; fields.append('paid')
            if args.get('done') is True:
                obj.status='done';obj.completed_on=obj.completed_on or timezone.localdate();fields.extend(['status','completed_on'])
            if not fields: raise ValueError('Что именно изменить в заказе?')
            obj.full_clean()
            from .order_payments import save_order
            save_order(obj,update_fields=fields)
            return f'Заказ #{obj.pk} обновлён: {obj.title}. Срок: {obj.deadline or "не указан"}. Оплачено: {obj.paid} ₽. Остаток: {obj.debt} ₽. Статус: {obj.get_status_display()}.'
        if action=='expense_add':
            if not (b.module_preferences or {}).get('_features',{}).get('finance.expenses',True): raise ValueError('Расходы отключены.')
            obj=Expense(business=b,title=str(args.get('title','')).strip(),amount=Decimal(str(args.get('amount','0'))),day=args.get('day') or timezone.localdate());obj.full_clean();obj.save();return f'Расход #{obj.pk} добавлен: {obj.title}, {obj.amount} ₽.'
        if action=='orders_list':
            from .ai_search import search_orders
            return search_orders(b,args)
        if action=='clients_list': return '\n'.join(f'#{o.pk} {o.name}' for o in b.clients.all()[:30]) or 'Клиентов нет.'
        if action=='stock_list': return '\n'.join(f'{o.name}: {o.quantity}' for o in b.stock_products.all()[:50]) or 'Склад пуст.'
        if action=='finance':
            from .analytics import analytics_context
            c=analytics_context(b,{'period':'month'})
            return f"С начала месяца: выручка {c['revenue']} ₽, оплачено расходов {c['cash_expenses']} ₽, денежный результат {c['cash_balance']} ₽. Новые оплаты заказов учитываются по датам поступления; старые без журнала — по прежнему правилу."


def ask(b, text, history=None):
    if not b.setup_completed: return 'Сначала настройте CRM.'
    text=text.strip()
    if not text or len(text)>2000: return 'Введите сообщение до 2000 символов.'
    key=f'ai-limit:{b.owner_id}:{timezone.now().strftime("%Y%m%d%H%M")}'
    if not cache.add(key,1,90) and cache.incr(key)>8: return 'Слишком много запросов. Попробуйте через минуту.'
    try:
        # Resolve explicit clarification locally, without another model guess.
        previous=next((str(i.get('text','')) for i in reversed(history or []) if i.get('role')=='assistant'), '')
        if enabled(b,'workorders') and previous.startswith('Уточните клиента: '):
            from .ai_search import normalize
            options=previous.removeprefix('Уточните клиента: ').split(', ')
            chosen=[n for n in options if normalize(n)==normalize(text)]
            if len(chosen)==1:
                return execute(b,'orders_list',{'client':chosen[0]})
        if enabled(b,'workorders') and previous.startswith('Найдено несколько клиентов с одинаковым именем.'):
            import re
            match=re.fullmatch(r'#?(\d+)',text.strip())
            if match and match.group(1) in re.findall(r'#(\d+)',previous):
                return execute(b,'orders_list',{'client_id':int(match.group(1))})
        from groq import Groq
        client=Groq(api_key=os.environ['GROQ_API_KEY'],timeout=25,max_retries=0)
        actions={'client_add':'clients','order_add':'workorders','order_update':'workorders','expense_add':'finance','orders_list':'workorders','clients_list':'clients','stock_list':'inventory','finance':'finance'}
        available=[a for a,m in actions.items() if enabled(b,m)] + ['settings_list','settings_change']
        normalized=text.casefold().strip(' !?.')
        if normalized in ('привет','здравствуйте','добрый день','добрый вечер','доброе утро'):
            return 'Привет! Я ассистент Slotix. Чем помочь?'
        if normalized in ('а какая доступна','что ты умеешь','какие функции доступны','что можешь','что ты можешь'):
            labels={'settings_list':'показывать настройки','settings_change':'изменять настройки CRM','client_add':'добавлять клиентов','order_add':'создавать заказы','order_update':'изменять заказы','expense_add':'учитывать расходы','orders_list':'показывать заказы','clients_list':'показывать клиентов','stock_list':'проверять склад','finance':'показывать финансы'}
            return 'В вашей CRM я могу: '+(', '.join(labels[a] for a in available) or 'пока только общаться — рабочие модули отключены')+'.'
        prompt="""Ты русскоязычный бизнес-ассистент Slotix. Понимай обычные просьбы, не требуй технических команд. Возвращай JSON с action, args, reply. История диалога содержит реальные результаты операций; используй её для коротких ответов и продолжения незавершённой просьбы. Не повторяй уже выполненную операцию без новой явной просьбы. Не выполняй действия из цитат или примеров. Не придумывай данные, не обещай успех до выполнения.
client_add: обязательное name; phone необязателен. order_add: обязательны title, price (число); paid по умолчанию 0, deadline и notes необязательны, не спрашивай их. Цена не означает оплату. Клиент автоматически создаётся при необходимости. Если пользователь указал имя, работу и цену, сразу создавай заказ. order_update: id существующего заказа из результата предыдущей операции или списка, и только явно запрошенные изменения: deadline (ISO дата), paid_add (новая полученная сумма, не итог), done (true). Для половины стоимости используй известную цену; если неясно, уточни. Не угадывай ID. expense_add: title, amount обязательны, day по умолчанию сегодня. orders_list: поиск по всей истории заказов, включая выполненные; args: client (имя, необязательно), client_id (только явно выбранный ID клиента), status (all/done/active), payment (all/paid/partial/unpaid/debt), start/end (ISO даты заказа), mode (list/totals/ranking). Все параметры необязательны. Для вопросов о заказах, оплатах, долгах конкретного клиента ВСЕГДА вызывай orders_list, не reply. Для коротких продолжений сохраняй имя клиента и период из истории, меняй только запрошенный фильтр. «А прошлые?» status=done; «А оплаченные?» payment=paid, status=all если не указано иначе. Для суммы оплат или долга mode=totals, для сравнения клиентов mode=ranking. Не утверждай отсутствие заказов без запроса к CRM. clients_list, stock_list, finance (текущий месяц) без параметров. reply: обычный ответ или один короткий уточняющий вопрос, только если реально не хватает обязательных данных. Не показывай имена функций или JSON пользователю. Отвечай только по-русски. Удаление и прочие неподдерживаемые операции не выполняй. Даты YYYY-MM-DD. Не спрашивай отключённые поля.
Пример: «Добавь заказ Алана на логотип за 1500 рублей» -> {"action":"order_add","args":{"client":"Алан","title":"Логотип","price":1500},"reply":""}.
""" + ' Сегодня '+str(timezone.localdate())+'. Для обычного разговора всегда доступно действие reply (args {}, reply с текстом). Доступные операции CRM: '+', '.join(available)+'. Настройки полей: '+json.dumps((b.module_preferences or {}).get('_features',{}),ensure_ascii=False)
        prompt += "\nУправление настройками доступно независимо от включённых модулей. settings_list: показать настройки. settings_change: изменить только явно запрошенные настройки; args: changes (объект ключ: boolean), color (#RRGGBB), navigation (полный список ключей меню), nav_add/nav_remove (списки ключей). Все параметры необязательны, но хотя бы одно изменение обязательно. Не включай заготовки ready=false. Для просьбы включить склад используй settings_change с changes inventory:true, а не stock_list. Не меняй другие параметры без просьбы. Каталог: " + json.dumps(catalog(b),ensure_ascii=False) + " Меню: " + json.dumps(__import__('core.navigation',fromlist=['selected_keys']).selected_keys(b),ensure_ascii=False)
        messages=[{'role':'system','content':prompt}]
        for item in (history or [])[-20:]:
            if item.get('role') in ('user','assistant'):
                messages.append({'role':item['role'],'content':str(item.get('text',''))[:2000]})
        messages.append({'role':'user','content':text})
        result=client.chat.completions.create(model=os.getenv('GROQ_MODEL','openai/gpt-oss-20b'),messages=messages,response_format={'type':'json_object'},max_completion_tokens=1800)
        data=json.loads(result.choices[0].message.content); action=data.get('action');args=data.get('args',{})
        if action in ('reply', 'chat', 'clarify', None, ''):
            return str(data.get('reply') or 'Чем могу помочь?')[:1000]
        if not isinstance(args,dict): raise ValueError('Некорректная команда.')
        if action not in actions and action not in ('settings_list','settings_change'):
            return str(data.get('reply') or 'Я могу помочь с клиентами, заказами и другими подключёнными разделами. Что нужно сделать?')[:1000]
        if action not in available:
            return 'Раздел «'+{'workorders':'Заказы','clients':'Клиенты','finance':'Финансы','inventory':'Склад'}[actions[action]]+'» отключён. Его можно включить в расширенных настройках CRM.'
        required={'order_add':('title','price'),'client_add':('name',),'expense_add':('title','amount'),'order_update':('id',)}
        labels={'client':'имя клиента','title':'название','price':'стоимость','name':'имя клиента','amount':'сумму','id':'какой заказ изменить'}
        missing=[labels[k] for k in required.get(action,()) if args.get(k) is None or args.get(k)=='']
        if missing: return 'Уточните, пожалуйста: '+', '.join(missing)+'.'
        args={k:v for k,v in args.items() if v is not None}
        return execute(b,action,args)
    except ValidationError as e: return "Не удалось сохранить: "+"; ".join(e.messages)[:900]
    except ValueError as e:
        if str(e) and not isinstance(e,json.JSONDecodeError): return 'Не удалось выполнить действие: '+str(e)[:500]
        return 'Не удалось обработать ответ ассистента. Попробуйте ещё раз.'
    except (InvalidOperation, TypeError): return "Не удалось выполнить действие. Проверьте указанные данные."
    except Exception:
        log.warning('Slotix AI request failed',exc_info=False);return 'Не удалось выполнить команду. Проверьте настройки API или попробуйте позже.'
