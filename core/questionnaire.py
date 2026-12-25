"""Industry-specific onboarding and settings schema."""
# key, question, prerequisite (optional)
COMMON = [('staff','У вас есть сотрудники?',None),('online','Нужна самостоятельная онлайн-запись клиентов?',None),('notify_hour','Отправлять напоминания за час?',None),('notify_day','Отправлять напоминания за сутки?',None),('bookings.deposit','Берёте предоплату?',None),('finance.debts','Нужно учитывать задолженности?',None)]
STOCK = [('inventory','Нужен учёт складских остатков?',None),('inventory.suppliers','Учитывать поставщиков?','inventory'),('inventory.cost','Учитывать закупочные цены?','inventory'),('inventory.minimum','Контролировать минимальные остатки?','inventory')]
PAY = [('payroll','Рассчитывать зарплату сотрудников?','staff'),('payroll.percent','Оплата зависит от процента выручки?','payroll')]
SCENARIOS = {
 'beauty': STOCK + [('inventory.consumption','Списывать материалы при оказании услуг?','inventory'),('sales','Продаёте косметику?',None),('passes','Продаёте абонементы?',None),('loyalty','Используете скидки и бонусы?',None)] + PAY,
 'auto': [('vehicles','Вести карточки автомобилей?',None),('vehicles.vin','Хранить VIN?','vehicles'),('vehicles.plate','Хранить госномер?','vehicles'),('vehicles.mileage','Учитывать пробег?','vehicles'),('orders','Используете заказ-наряды?',None),('orders.posts','Учитывать ремонтные посты?','orders')] + STOCK + [('sales','Продаёте запчасти отдельно?',None),('loyalty','Используете скидки?',None)] + PAY,
 'rental': [('rooms','Нужно вести карточки залов или помещений?',None),('rooms.capacity','Учитывать вместимость?','rooms'),('hourly','Используете почасовые тарифы?',None),('hourly.timer','Нужен таймер посещения?','hourly'),('hourly.extend','Разрешаете продление?','hourly'),('hourly.weekend','Есть особые тарифы выходного дня?','hourly'),('sales','Есть бар или продажа товаров?',None)] + STOCK + [('loyalty','Используете скидки?',None)] + PAY,
 'education': [('groups','Проводите групповые занятия?',None),('groups.capacity','Ограничивать число участников?','groups'),('groups.attendance','Учитывать посещаемость?','groups'),('passes','Продаёте абонементы?',None),('passes.freeze','Разрешаете заморозку?','passes'),('sales','Продаёте учебные или спортивные товары?',None)] + STOCK + [('loyalty','Используете скидки?',None)] + PAY,
 'solo': [('projects','Работаете над проектами?',None),('projects.tasks','Вести задачи внутри проектов?','projects'),('visits','Выезжаете к клиентам?',None),('visits.travel','Учитывать стоимость выезда?','visits'),('bookings.custom_price','Цена заказа индивидуальна?',None)] + PAY,
}

def questions(kind=None):
    # Parents precede children; only functioning options are offered.
    return [
        ('bookings','Нужны записи по времени?',None),
        ('clients','Нужна отдельная клиентская база?',None),
        ('services','Нужен каталог услуг?',None),
        ('staff','Нужен раздел сотрудников?',None),
        ('workorders','Принимаете индивидуальные заказы?',None),
        ('workorders.deadline','У заказов есть сроки выполнения?','workorders'),
        ('workorders.notes','Нужны комментарии к заказам?','workorders'),
        ('workorders.payment','Учитывать оплату и остаток по заказам?','workorders'),
        ('workorders.revisions','Учитывать количество правок?','workorders'),
        ('completed_work','Нужен отчёт о выполненных заказах?','workorders'),
        ('finance','Нужна финансовая аналитика и расходы?',None),
        ('inventory','Нужен склад?',None),
        ('inventory.cost','Учитывать закупочную цену?','inventory'),
        ('inventory.minimum','Контролировать минимальные остатки?','inventory'),
        ('online','Нужна публичная онлайн-запись?','bookings'),
        ('notify_hour','Напоминать за час?','bookings'),
        ('notify_day','Напоминать за сутки?','bookings'),
    ]

def parse_answers(kind, data):
    answers = {}
    for key, _, parent in questions(kind):
        if (parent and not answers.get(parent)) or (key == 'online' and not all(answers.get(k) for k in ('clients','services','staff'))):
            answers[key] = False
            continue
        value = data.get('q_' + key)
        if value not in ('yes','no'):
            raise ValueError('Ответьте на все показанные вопросы.')
        answers[key] = value == 'yes'
    return answers

def apply_answers(business, answers):
    prefs = dict(business.module_preferences or {})
    features = dict(prefs.get('_features', {}))
    for key, value in answers.items():
        if '.' in key:
            features[key] = value
        elif key == 'online':
            business.online_booking = value
            prefs[key] = value
        elif key in ('notify_hour','notify_day'):
            setattr(business,key,value)
        else:
            prefs[key] = value
    business.online_booking = bool(prefs.get('online') and all(prefs.get(k) for k in ('bookings','clients','services','staff')))
    prefs['online'] = business.online_booking
    prefs['_features'] = features
    business.module_preferences = prefs
    from .navigation import available
    prefs['_navigation'] = [k for k in ('workorders','bookings','inventory','finance','clients','services','staff','completed_work') if k in {r[0] for r in available(business)}][:4]
    business.module_preferences = prefs
    business.save(update_fields=['module_preferences','online_booking','notify_hour','notify_day'])
