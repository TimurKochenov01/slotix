"""Reusable starting configurations; no fabricated sample records."""
from django.db import transaction
from .constructor import lock,create_section,create_field,place_on_home

def field(code,name,kind='text',**extras):
    return dict(code=code,name=name,kind=kind,**extras)

def table(key,name,statuses,fields):
    return dict(key=key,name=name,statuses=statuses,fields=fields)

LEAD=table('leads','Воронка продаж', ['Новая заявка','Переговоры','Предложение',{'name':'Сделка','closed':True},{'name':'Отказ','closed':True}],
    [field('client','Клиент','client'),field('source','Источник'),field('budget','Бюджет','money'),field('staff','Ответственный','staff'),field('contact','Телефон')])
TASKS=table('jobs','Рабочие задачи',['Новая','В работе',{'name':'Готово','closed':True}],
    [field('staff','Исполнитель','staff'),field('order','Заказ','order'),field('priority','Приоритет','choice',options=['Низкий','Обычный','Высокий']),field('note','Описание','long_text')])
DELIVERY=table('delivery','Доставка',['Новая','В пути',{'name':'Доставлена','closed':True},{'name':'Отменена','closed':True}],
    [field('client','Клиент','client'),field('address','Адрес'),field('staff','Курьер','staff'),field('fee','Стоимость','money'),field('order','Заказ','order')])
DOCS=table('documents','Документы',['Черновик','На согласовании',{'name':'Подписан','closed':True}],
    [field('client','Клиент','client'),field('number','Номер договора'),field('amount','Сумма','money'),field('signed','Дата подписания','date'),field('file','Документ','file')])
ESTIMATE=table('estimate','Сметы',['Черновик','Согласование',{'name':'Принята','closed':True}],
    [field('client','Клиент','client'),field('qty','Количество','number'),field('rate','Цена за единицу','money'),field('total','Расчётная сумма','formula',expression='qty * rate'),field('note','Работы и материалы','long_text')])
RECURRING=table('recurring','Регулярные платежи',['Ожидается','Просрочен',{'name':'Оплачен','closed':True}],
    [field('client','Клиент','client'),field('amount','Сумма','money'),field('frequency','Периодичность','choice',options=['Неделя','Месяц','Квартал','Год']),field('payment_date','Дата оплаты','date')])
SUPPORT=table('support','Обращения клиентов',['Новое','В работе','Ожидает ответа',{'name':'Решено','closed':True}],
    [field('client','Клиент','client'),field('staff','Ответственный','staff'),field('message','Обращение','long_text'),field('priority','Приоритет','choice',options=['Обычный','Срочный'])])
ASSETS=table('assets','Оборудование',['В эксплуатации','Обслуживание',{'name':'Выведено','closed':True}],
    [field('serial','Серийный номер'),field('location','Место'),field('service_day','Следующее обслуживание','date'),field('cost','Стоимость','money'),field('staff','Ответственный','staff')])
TIME=table('time','Учёт времени',['Запланировано',{'name':'Подтверждено','closed':True}],
    [field('staff','Сотрудник','staff'),field('order','Заказ','order'),field('day','Дата','date'),field('hours','Часы','number'),field('rate','Ставка','money'),field('total','Сумма','formula',expression='hours * rate')])

def preset(label,modules,sections,features=()):
    return dict(label=label,modules=modules.split(),sections=sections,features=features)

PRESETS={
 'beauty':preset('Салоны красоты','clients services bookings staff finance inventory sales loyalty payroll',[LEAD,SUPPORT],['staff.schedules','sales.returns','payroll.percent']),
 'auto':preset('Автосервисы','clients staff vehicles orders inventory stockdocs finance payroll',[SUPPORT,ASSETS],['vehicles.vin','vehicles.plate','vehicles.mileage','payroll.piecework']),
 'fitness':preset('Фитнес-клубы','clients staff groups passes rooms finance payroll',[LEAD,RECURRING],['passes.attendance','passes.expiry','passes.freeze','payroll.percent']),
 'retail':preset('Магазины и интернет-магазины','clients inventory stockdocs sales finance loyalty staff',[DELIVERY,SUPPORT],['inventory.cost','inventory.minimum','sales.returns']),
 'education':preset('Школы и курсы','clients staff groups passes services bookings finance',[LEAD,RECURRING,table('courses','Учебные программы',['Набор','Обучение',{'name':'Завершено','closed':True}],[field('trainer','Преподаватель','staff'),field('price','Стоимость','money'),field('start','Начало','date')])],['passes.attendance','passes.expiry']),
 'cafe':preset('Кафе и пекарни','clients inventory stockdocs sales finance staff payroll loyalty',[ASSETS,DELIVERY],['inventory.minimum','sales.returns','payroll.fixed']),
 'construction':preset('Строительство и ремонт','clients staff workorders inventory stockdocs finance visits',[table('sites','Объекты строительства',['Заявка','В работе','Приёмка',{'name':'Сдан','closed':True}],[field('client','Заказчик','client'),field('address','Адрес'),field('budget','Бюджет','money'),field('staff','Прораб','staff'),field('order','Договорной заказ','order')]),ESTIMATE,DOCS,TASKS],['workorders.payment','workorders.deadline']),
 'realestate':preset('Недвижимость','clients staff workorders finance',[table('properties','Объекты недвижимости',['В продаже','Бронь',{'name':'Продан','closed':True}],[field('address','Адрес'),field('area','Площадь','number'),field('price','Цена','money'),field('client','Собственник','client'),field('file','Документ','file')]),LEAD,DOCS],['workorders.payment']),
 'manufacturing':preset('Производство и мебельные цеха','clients staff inventory stockdocs workorders finance payroll',[table('production_plan','Производственные задания',['План','В работе','Контроль качества',{'name':'Готово','closed':True}],[field('product','Продукция','product'),field('quantity','Количество','number'),field('material','Сырьё','product'),field('used','Расход сырья','number'),field('order','Заказ','order'),field('staff','Ответственный','staff')]),ESTIMATE,ASSETS,DELIVERY],['inventory.cost','payroll.piecework']),
 'logistics':preset('Логистика и курьерские службы','clients staff workorders finance vehicles',[DELIVERY,ASSETS,TIME],['vehicles.plate','vehicles.mileage']),
 'it':preset('IT и разработка','clients staff workorders projects finance',[LEAD,TASKS,TIME,DOCS,SUPPORT],['projects.tasks','projects.deadlines','workorders.payment']),
 'photo':preset('Фотостудии и прокат','clients staff rooms hourly finance inventory sales',[LEAD,ASSETS,ESTIMATE],['hourly.timer','hourly.extend','hourly.weekend','hourly.reservations']),
 'repair':preset('Ремонтные мастерские','clients staff workorders inventory stockdocs finance visits',[SUPPORT,ESTIMATE,ASSETS],['workorders.payment','workorders.deadline','visits.materials']),
 'agency':preset('Рекламные агентства','clients staff workorders projects finance',[LEAD,TASKS,TIME,DOCS,ESTIMATE],['workorders.revisions','projects.tasks']),
 'solo':preset('Частные специалисты','clients workorders finance bookings services',[LEAD,TIME,DOCS],['workorders.payment']),
}

@transaction.atomic
def apply_preset(b,key):
    if key not in PRESETS: raise ValueError('Неизвестная конфигурация.')
    b=lock(b); spec=PRESETS[key]
    from .navigation import available, selected_keys
    from .modules import CORE, core_enabled
    previously_enabled={k for k,_,_ in available(b)}
    previous_nav=selected_keys(b)
    prefs=dict(b.module_preferences or {})
    prefs['_navigation']=previous_nav
    for core in CORE: prefs.setdefault(core,core_enabled(b,core))
    for module in spec['modules']: prefs[module]=True
    features=dict(prefs.get('_features',{}))
    for feature in spec['features']: features[feature]=True
    prefs['_features']=features
    b.module_preferences=prefs; b.save(update_fields=['module_preferences'])
    made=[]
    for item in spec['sections']:
        unique='preset:'+item['key']
        if b.custom_sections.filter(template_key=unique).exists() or b.custom_sections.filter(name__iexact=item['name'],archived=False).exists(): continue
        s=create_section(b,item['name'],statuses=item['statuses'],template_key=unique,pin=False)
        for f in item['fields']: create_field(b,s,**f)
        made.append(s)
    b.refresh_from_db()
    place_on_home(b,[k for k,_,_ in available(b) if k in spec['modules'] and k not in previously_enabled]+[s.nav_key for s in made])
    # Preserve the existing bottom menu and pin only newly enabled native modules.
    return made

TABLES={item['key']:item for spec in PRESETS.values() for item in spec['sections']}

@transaction.atomic
def install_table(b,key):
    b=lock(b)
    if key not in TABLES: raise ValueError('Неизвестный шаблон.')
    spec=TABLES[key]
    section=b.custom_sections.filter(template_key='preset:'+key).first()
    if section:
        if section.archived: raise ValueError('Восстановите этот раздел из архива.')
    else:
        section=create_section(b,spec['name'],statuses=spec['statuses'],template_key='preset:'+key,pin=False)
        for f in spec['fields']: create_field(b,section,**f)
    b.refresh_from_db()
    from .ai_control import dependencies
    dependencies(b,[f['kind'] for f in spec['fields']])
    place_on_home(b,[section.nav_key])
    return section
