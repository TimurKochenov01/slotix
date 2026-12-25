from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from .workspaces import active_business

# label, description, implemented
CATALOG = {
    'workorders': ('Свободные заказы', 'Индивидуальная цена, оплата и сроки без расписания', True),
    'staff': ('Сотрудники', 'Мастера и рабочие графики', True),
    'online': ('Онлайн-запись', 'Публичная ссылка и запись клиентов', True),
    'inventory': ('Склад', 'Остатки, поступления и списания', True),
    'outlets': ('Филиалы и склады','Перемещения, остатки и продажи по точкам',True),
    'stockdocs': ('Закупки и производство','Поставщики, поступления и выпуск продукции', True),
    'custom_tasks': ('Задачи и напоминания','Ручные и автоматические задачи конструктора', True),
    'sales': ('Продажа товаров', 'Розничные продажи и бар', True),
    'payroll': ('Зарплата', 'Проценты и выплаты сотрудникам', True),
    'passes': ('Абонементы', 'Пакеты посещений и остаток занятий', True),
    'vehicles': ('Автомобили', 'VIN, госномер и история обслуживания', True),
    'orders': ('Заказ-наряды', 'Работы и запчасти', True),
    'rooms': ('Помещения', 'Залы, кабинеты и посты', True),
    'hourly': ('Почасовые тарифы', 'Расчёт времени аренды', True),
    'groups': ('Групповые занятия', 'Вместимость и посещаемость', True),
    'loyalty': ('Лояльность', 'Скидки и сертификаты', True),
    'projects': ('Проекты и задачи', 'Этапы индивидуальных заказов', True),
    'visits': ('Выездные услуги', 'Адреса и выезды', True),
}
DEFAULTS = {
    'beauty': 'staff online inventory sales payroll loyalty',
    'auto': 'staff online inventory sales payroll vehicles orders loyalty',
    'rental': 'online inventory sales rooms hourly loyalty',
    'education': 'staff online payroll passes groups loyalty',
    'solo': 'workorders projects visits',
}
OPTIONAL = {
    'beauty': 'passes rooms hourly', 'auto': 'rooms hourly',
    'rental': 'staff payroll passes', 'education': 'inventory sales rooms hourly',
    'solo': 'inventory sales',
}

# Feature preferences are stored separately inside the existing JSON field.
FEATURES = {
    'workorders': [('deadline','Срок выполнения'), ('notes','Комментарий'), ('payment','Учёт оплаты и долга'), ('revisions','Количество правок')],
    'staff': [('schedules', 'Графики сотрудников'), ('commissions', 'Проценты от услуг')],
    'online': [('cancel', 'Самостоятельная отмена'), ('reschedule', 'Самостоятельный перенос'), ('deposit', 'Предоплата')],
    'inventory': [('suppliers', 'Поставщики'), ('cost', 'Закупочные цены'), ('minimum', 'Минимальные остатки'), ('units', 'Единицы измерения'), ('consumption', 'Автоматические списания')],
    'sales': [('retail', 'Розничные продажи'), ('returns', 'Возвраты'), ('discount', 'Скидки на товары')],
    'payroll': [('fixed', 'Оклад'), ('percent', 'Проценты'), ('piecework', 'Сдельная оплата')],
    'passes': [('freeze', 'Заморозка'), ('expiry', 'Срок действия'), ('attendance', 'Учёт посещений')],
    'vehicles': [('vin', 'VIN'), ('plate', 'Госномер'), ('mileage', 'Пробег'), ('history', 'История обслуживания')],
    'orders': [],
    'rooms': [('capacity', 'Вместимость'), ('equipment', 'Оборудование')],
    'hourly': [('timer', 'Таймер'), ('extend', 'Продление'), ('weekend', 'Тарифы по дням недели и времени суток'), ('reservations','Новые бронирования')],
    'groups': [], # Capacity and attendance are mandatory safeguards.
    'loyalty': [],
    'projects': [('tasks', 'Задачи'), ('stages', 'Этапы'), ('debt', 'Задолженность'), ('deadlines', 'Дедлайны'), ('revisions', 'Правки'), ('time', 'Учёт рабочего времени')],
    'visits': [('address', 'Адрес выезда'), ('travel', 'Стоимость выезда'), ('materials','Добавление складских материалов')],
}
CORE = {
    'bookings': ('Записи и расписание', [('buffer', 'Интервалы между записями'), ('deposit', 'Предоплата'), ('custom_price', 'Индивидуальная цена')]),
    'services': ('Услуги и тарифы', [('categories', 'Категории услуг'), ('materials', 'Расходные материалы')]),
    'clients': ('Клиенты', [('fields', 'Дополнительные поля'), ('history', 'История посещений')]),
    'finance': ('Финансы', [('payment_types', 'Способы оплаты'), ('debts', 'Задолженности')]),
}


def module_rows(business):
    allowed = list(CATALOG)
    defaults = DEFAULTS.get(business.business_type, 'online').split()
    prefs = business.module_preferences or {}
    rows=[dict(key=k,label=CATALOG[k][0],description=CATALOG[k][1],ready=CATALOG[k][2],selected=CATALOG[k][2] and (business.online_booking if k=='online' else prefs.get(k,k in defaults))) for k in allowed]
    if business.pk:
        rows.extend(dict(key=s.nav_key,label=s.name,description=s.description or 'Пользовательский раздел',ready=True,selected=prefs.get(s.nav_key,True)) for s in business.custom_sections.filter(archived=False).order_by('pk'))
    return rows



def feature_rows(business, key, features):
    prefs = (business.module_preferences or {}).get('_features', {})
    return [dict(key=f'{key}.{code}', label=label, ready=True, selected=prefs.get(f'{key}.{code}', (key == 'workorders' and code != 'revisions') or (key,code) in {('online','cancel'),('online','reschedule'),('hourly','reservations'),('visits','materials')})) for code, label in features]


def core_enabled(business, key):
    prefs = business.module_preferences or {}
    if key in prefs:
        return bool(prefs[key])
    if key == 'bookings' and business.business_type in ('solo','universal') and prefs.get('workorders') and not business.online_booking:
        return False
    return True


def feature_enabled(business, module, feature):
    # For future implementations: preferences alone do not implement a feature.
    rows = {row['key']: row for row in module_rows(business)}
    if module in CORE and not core_enabled(business, module):
        return False
    if module not in CORE and (module not in rows or not rows[module]['selected']):
        return False
    return bool((business.module_preferences or {}).get('_features', {}).get(f'{module}.{feature}', (module,feature) in {('online','cancel'),('online','reschedule'),('hourly','reservations'),('visits','materials')}))


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET', 'POST'])
def module_settings(request):
    business = active_business(request)
    if not business or not business.setup_completed:
        return redirect('/')
    from .ai_requirements import DEPENDENCIES
    rows = module_rows(business)
    for row in rows:
        row['features'] = feature_rows(business, row['key'], FEATURES.get(row['key'], []))
    core_rows = [dict(key=k, label=label, selected=core_enabled(business,k), features=feature_rows(business, k, features)) for k, (label, features) in CORE.items()]
    from .navigation import available, selected_keys, all_choices, home_keys
    if request.method == 'POST' and request.POST.get('action') == 'appearance':
        return appearance_settings(request)
    if request.method == 'POST':
        from django.db import transaction
        from .models import Business
        from django.shortcuts import get_object_or_404
        with transaction.atomic():
            business = get_object_or_404(Business.objects.select_for_update(), pk=business.pk, owner=request.user)
            prefs = dict(business.module_preferences or {})
            selected = set(request.POST.getlist('modules'))
            if request.POST.get('layout_version') == '2':
                selected.update(k for k in request.POST.getlist('home_navigation') if k in CORE or (k in {r['key'] for r in rows if r['ready']} and k != 'online'))
            features = set(request.POST.getlist('features'))
            allowed=set(CORE)|{r['key'] for r in rows if r['ready']}
            queue=list(selected & allowed)+[f for f in features if f.split('.')[0] in selected]
            while queue:
                for dep in DEPENDENCIES.get(queue.pop(),()):
                    if "." in dep and dep not in features:
                        features.add(dep)
                        queue.append(dep)
                    dep=dep.split(".")[0]
                    if dep in allowed and dep not in selected:
                        selected.add(dep)
                        queue.append(dep)
            for row in rows:
                if row['ready']:
                    prefs[row['key']] = row['key'] in selected
            for key in CORE:
                prefs[key] = key in selected
            if prefs.get('outlets') or prefs.get('stockdocs') or prefs.get('sales') or (prefs.get('services') and 'services.materials' in features) or (prefs.get('visits') and 'visits.materials' in features): prefs['inventory'] = True
            business.online_booking = 'online' in selected and all(prefs.get(k) for k in ('bookings','clients','services','staff'))
            prefs['online'] = business.online_booking
            business.notify_hour = prefs['bookings'] and 'notify_hour' in request.POST
            business.notify_day = prefs['bookings'] and 'notify_day' in request.POST
            stored = dict(prefs.get('_features', {}))
            for row in rows + core_rows:
                for feature in row['features']:
                    if feature['ready']:
                        stored[feature['key']] = feature['key'] in features
            prefs['_features'] = stored
            if 'manual_option' in request.POST:
                prefs['_manual_clients']=not prefs['clients'] and 'manual_clients' in request.POST
            elif prefs['clients']:prefs['_manual_clients']=False
            prefs['completed_work'] = 'completed_work' in request.POST and prefs['workorders']
            business.module_preferences = prefs
            allowed_nav = {k for k, _, _ in available(business)}
            prefs['_navigation'] = list(dict.fromkeys(k for k in request.POST.getlist('navigation') if k in allowed_nav))[:4]
            if request.POST.get('layout_version') == '2':
                prefs['_home_navigation'] = list(dict.fromkeys(k for k in request.POST.getlist('home_navigation') if k in allowed_nav and k not in prefs['_navigation']))
            business.save(update_fields=['module_preferences', 'online_booking', 'notify_hour', 'notify_day'])

        return redirect('module_settings')
    nav=selected_keys(business)
    home=home_keys(business)
    choices=all_choices(business)
    def ordered(keys):
        rank={k:i for i,k in enumerate(keys)}
        return sorted(choices,key=lambda item:rank.get(item[0],len(keys)))
    return render(request,'module_settings.html',dict(business=business,manual_clients=business.module_preferences.get('_manual_clients',False),rows=rows,core_rows=core_rows,
        dependencies=DEPENDENCIES,nav_choices=ordered(nav),nav_selected=nav,home_selected=home,
        home_choices=ordered(home),workorders_available=any(r['key']=='workorders' for r in rows),
        workorders_selected=any(r['key']=='workorders' and r['selected'] for r in rows)))


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET', 'POST'])
def appearance_settings(request):
    from django.contrib import messages
    from .industry import theme_color
    business = active_business(request)
    if business is None:
        return redirect('workspaces')
    if request.method == 'POST':
        color = request.POST.get('color', '')
        if theme_color(color) != color:
            messages.error(request, 'Укажите корректный цвет.')
        else:
            business.color = color
            business.save(update_fields=['color'])
            messages.success(request, 'Оформление сохранено.')
        return redirect('appearance_settings')
    return render(request, 'appearance_settings.html', {'business': business})
