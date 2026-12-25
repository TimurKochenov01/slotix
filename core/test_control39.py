from django.contrib.auth import get_user_model
from django.test import TestCase
from django import forms
from django.utils import timezone
from .models import Business,WorkOrder
from .ai_agent import ask
from .ai_control import menus,process,snapshot
from .ai_configuration import catalog
from .business_presets import TABLES,PRESETS
from .workorders import OrderForm

class ControlTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='control')
        self.client.force_login(self.user)
        self.b=Business.objects.create(owner=self.user,name='КиноХауз',business_type='universal',
            slug='control',setup_completed=True,lifetime=True,notify_hour=False,module_preferences={
                'staff':False,'bookings':True,'clients':False,'inventory':False,'sales':False,
                'workorders':False,'finance':True,'_navigation':['finance'],'_home_navigation':['bookings']})
        self.session={}
        self.key=f'ai_pending_{self.b.pk}'

    def chat(self,text):
        self.b.refresh_from_db()
        reply=ask(self.b,text,[],self.session)
        self.b.refresh_from_db()
        return reply

    def do(self,text):
        before=snapshot(self.b)
        result=self.chat(text)
        self.assertIn(self.key,self.session,(text,result))
        self.assertEqual(snapshot(self.b),before)
        done=self.chat('Подтверждаю')
        self.assertIn('сохранены и проверены',done,done)
        return result

    def test_delivery(self):
        msg='Добавь в боковое меню раздел "Доставка"'
        self.assertIn('Адрес',self.chat(msg))
        self.assertFalse(self.b.custom_sections.exists())
        self.chat('Отмена')
        self.assertFalse(self.b.custom_sections.exists())
        self.do(msg)
        s=self.b.custom_sections.get()
        self.assertEqual(s.fields.count(),5)
        self.assertIn(s.nav_key,menus(self.b)['side'])
        self.assertNotIn(s.nav_key,menus(self.b)['home'])
        self.assertIn('Уже настроено',self.chat(msg))
        self.assertEqual(self.b.custom_sections.count(),1)
        self.do('Убери Доставку из бокового меню')
        self.assertNotIn(s.nav_key,menus(self.b)['side'])
        self.do('Добавь Доставку в боковое меню')
        self.do('Отключи доставку')
        self.do('Включи доставку')
        self.assertEqual(self.b.custom_sections.count(),1)

    def test_home(self):
        self.do('Добавь склад на главную')
        self.assertEqual(menus(self.b)['home'],['bookings','inventory'])
        self.do('Убери склад с главной')
        self.assertTrue(catalog(self.b)['inventory']['enabled'])

    def test_favorites(self):
        self.do('Добавь склад в нижнюю панель')
        self.do('Поменяй местами финансы и склад')
        self.assertEqual(menus(self.b)['pins'],['inventory','finance'])
        self.do('Перемести финансы в избранном на 1 место')
        self.assertEqual(menus(self.b)['pins'],['finance','inventory'])
        self.do('Настрой избранное: Склад, Клиенты, Финансы, Записи')
        self.assertIn('четыре',self.chat('Добавь продажи в избранное'))
        self.assertFalse(catalog(self.b)['sales']['enabled'])
        self.assertNotIn(self.key,self.session)

    def test_settings(self):
        self.do('Включи почасовой тариф и групповые занятия')
        for k in ['hourly','rooms','groups','staff','clients']:self.assertTrue(catalog(self.b)[k]['enabled'])
        self.do('Включи графики сотрудников')
        self.do('Включи закупочные цены')
        self.do('Отключи графики сотрудников')
        self.assertFalse(catalog(self.b)['staff.schedules']['enabled'])
        self.assertTrue(catalog(self.b)['inventory']['enabled'])

    def test_disabled(self):
        self.assertIn('Подключить',self.chat('Покажи остатки на складе'))
        self.assertFalse(catalog(self.b)['inventory']['enabled'])
        self.assertIn('Склад пуст',self.chat('Подтверждаю'))
        self.assertTrue(catalog(self.b)['inventory']['enabled'])

    def test_undo(self):
        initial=snapshot(self.b)
        self.do('Включи продажи')
        self.assertTrue(catalog(self.b)['inventory']['enabled'])
        self.assertIn('Сначала отключите',self.chat('Отключи склад'))
        self.assertIn('Продажа товаров',self.chat('Покажи историю настроек'))
        self.do('Отмени последнее изменение настроек')
        self.assertEqual(snapshot(self.b),initial)

    def test_expired(self):
        self.chat('Включи продажи')
        self.session[self.key]['time']-=601
        self.assertIn('Нет актуальной',self.chat('Подтверждаю'))
        self.assertFalse(self.b.control_log.exists())

    def test_stale(self):
        self.chat('Включи продажи')
        self.b.name='Новое'
        self.b.save()
        self.assertIn('изменились',self.chat('Подтверждаю'))
        self.assertFalse(self.b.control_log.exists())

    def test_appearance(self):
        self.do('Сделай интерфейс более компактным')
        self.do('Скрой нижнюю панель')
        self.do('Установи тёплый фон')
        self.do('Скругли углы карточек')
        self.do('Поменяй основной цвет CRM на зелёный')
        self.assertEqual(self.b.color,'#059669')
        self.assertEqual(self.b.module_preferences['_appearance'],dict(shape='round',density='compact',dock='off',canvas='warm'))

    def test_profile(self):
        self.do('Переименуй CRM в Кино')
        self.do('Измени описание CRM на Кинозалы')
        self.assertEqual((self.b.name,self.b.description),('Кино','Кинозалы'))
        self.do('Отключи уведомления о новых записях')
        self.assertFalse(self.b.notify_new)

    def test_custom(self):
        self.do('Создай раздел «Оборудование сцены» с полями Цена: сумма, Модель: текст')
        self.do('Добавь поле "Вес": число в раздел "Оборудование сцены"')
        self.do('Добавь виджет «Оборудование сцены» на главную')
        s=self.b.custom_sections.get()
        self.assertEqual(s.fields.count(),3)
        self.assertEqual(self.b.module_preferences['_custom_dashboard'][s.nav_key],'count')
        self.do('Выведи сумму поля Цена из раздела Оборудование сцены на главную')
        self.assertEqual(self.b.module_preferences['_custom_dashboard'][s.nav_key],'field_1')

    def test_native(self):
        self.do('Добавь поле стоимости доставки в заказы')
        self.assertIsInstance(OrderForm(business=self.b).fields['extra_1'],forms.DecimalField)
        o=WorkOrder.objects.create(business=self.b,title='Заказ',price=100,extra_values={'extra_1':'55.00'})
        self.assertEqual(o.additional_fields[0][1],'55.00')
        self.assertContains(self.client.get('/orders/'),'55.00')

    def test_side_order(self):
        self.do('Включи продажи')
        self.do('Поменяй местами Склад и Продажа товаров в боковом меню')
        side=menus(self.b)['side']
        self.assertLess(side.index('sales'),side.index('inventory'))

    def test_cross(self):
        self.chat('Включи продажи')
        other=Business.objects.create(owner=self.user,name='Другой',slug='other',setup_completed=True,lifetime=True)
        plan=self.session[self.key]['control']
        with self.assertRaises(ValueError):process(other,plan['steps'],plan)
        self.assertFalse(other.control_log.exists())

    def test_api(self):
        def post(s):return self.client.post('/ai/',dict(message=s,space=self.b.pk),HTTP_X_SLOTIX_CHAT='1')
        self.assertContains(post('Добавь в боковое меню раздел «Доставка»'),'sxai-confirm')
        self.assertContains(post('Подтверждаю'),'data-refresh')
        self.assertContains(self.client.get('/ai/'),'data-sx="custom_')
        self.assertContains(post('Подтверждаю'),'Нет актуальной')

    def test_plan_failure(self):
        self.assertIn('Не нашёл',self.chat('Включи продажи и неизвестное'))
        self.assertFalse(catalog(self.b)['sales']['enabled'])
        self.assertNotIn(self.key,self.session)

    def test_all_ready(self):
        self.do('Включи все функции')
        for k,item in catalog(self.b).items():
            if item['ready']:self.assertTrue(item['enabled'],k)
        self.assertTrue(catalog(self.b)['online.deposit']['enabled'])
        self.assertIn('уже настроено',self.chat('Включи online.deposit').lower())

    def test_templates(self):
        for k,spec in TABLES.items():
            with self.subTest(template=k):
                result=self.chat('Добавь в боковое меню раздел «'+spec['name']+'»')
                self.assertIn(self.key,self.session,result)
                self.chat('Отмена')
                self.assertFalse(self.b.custom_sections.exists())

    def test_presets(self):
        for k,spec in PRESETS.items():
            with self.subTest(preset=k):
                result=self.chat('Подключи конфигурацию '+spec['label'])
                self.assertIn(self.key,self.session,result)
                self.chat('Отмена')
        self.do('Включи все функции, необходимые для работы кофейни')
        self.assertTrue(self.b.custom_sections.filter(template_key='preset:delivery').exists())

    def test_catalog(self):
        self.assertIn('Доставка',self.chat('Покажи все настройки'))
        self.assertIn('Главная',self.chat('Покажи меню'))

    def test_settings_picker(self):
        from .ai_control import controls
        from .control_commands import parse,lookup
        self.assertContains(self.client.get('/ai/'),'control-panel')
        for k,item in controls(self.b).items():
            if not item['ready']: continue
            with self.subTest(key=k):
                step=parse(self.b,'Включи '+item['target'])[0]
                self.assertEqual(lookup(self.b,step['args']['name']),k)
                if item['page']:
                    step=parse(self.b,'Добавь '+item['target']+' в боковое меню')[0]
                    self.assertEqual(lookup(self.b,step['args']['name']),k)

    def test_compound(self):
        self.do('Включи склад и добавь его на главную')
        self.assertIn('inventory',menus(self.b)['home'])
        self.do('Замени финансы на склад в избранном')
        self.assertEqual(menus(self.b)['pins'],['inventory'])

    def test_old_button(self):
        self.client.post('/ai/',dict(message='Включи продажи'))
        old=self.client.session[self.key]['time']
        self.client.post('/ai/',dict(message='Включи сотрудников'))
        r=self.client.post('/ai/',dict(message='Подтверждаю',confirm_token=str(old)))
        self.assertEqual(r.status_code,409)
        self.assertFalse(self.b.control_log.exists())

    def test_access(self):
        from datetime import timedelta
        self.b.lifetime=False
        self.b.trial_until=timezone.now()-timedelta(days=1)
        self.b.save()
        self.assertIn('недоступны',self.chat('Включи склад'))
        self.assertNotIn(self.key,self.session)

    def test_model_plan(self):
        plan=process(self.b,[dict(action='crm_control',args=dict(op='show',area='side',name='Доставка'))])
        self.assertFalse(self.b.custom_sections.exists())
        self.assertIn('проверены',process(self.b,plan['steps'],plan))
        self.assertTrue(self.b.custom_sections.exists())

    def test_native_edit(self):
        self.do('Добавь поле "Стоимость доставки" в заказы')
        response=self.client.post('/orders/',{'title':'Заявка','new_client':'Клиент','day':'2026-12-20','price':'450',
            'paid':'0','status':'new','extra_1':'70.00'})
        self.assertEqual(response.status_code,302)
        obj=self.b.workorders.get()
        self.assertEqual(obj.extra_values['extra_1'],'70.00')
        self.assertEqual(obj.price,450)

    def test_clearing_dependencies_together(self):
        self.do('Включи продажи')
        self.do('Отключи склад и продажи')
        self.assertFalse(catalog(self.b)['inventory']['enabled'])
        self.assertFalse(catalog(self.b)['sales']['enabled'])

    def test_all_triggers(self):
        from .control_commands import parse
        for k,item in catalog(self.b).items():
            if not item['ready']:continue
            with self.subTest(option=k):
                plan=process(self.b,parse(self.b,'Включи '+k))
                if not item['enabled']:self.assertIsNotNone(plan)
                self.assertFalse(self.b.control_log.exists())
