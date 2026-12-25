from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.urls import reverse
from .models import Business,Booking,WorkOrder
from .ai_agent import ask
from .adaptive import mode
from .ai_assistant import execute
from .operations import fields
from .business_presets import install_table
from .constructor import RecordForm
from .workorders import OrderForm

class AdaptiveTests(TestCase):
    def setUp(self):
        user=get_user_model().objects.create_user(username='solo41')
        self.client.force_login(user)
        self.b=Business.objects.create(owner=user,name='Дизайнер',business_type='universal',slug='solo41',
            setup_completed=True,lifetime=True,online_booking=False,module_preferences=dict(
                clients=False,staff=False,workorders=True,bookings=True,services=False,inventory=False,finance=True))
        self.data=dict(title='Логотип',day='2026-12-24',price='7000',paid='1000',status='new')
        self.session={}

    def switch(self,**prefs):
        self.b.module_preferences.update(prefs)
        self.b.save()

    def command(self,text):
        result=ask(self.b,text,[],self.session)
        self.assertIn('ai_pending_'+str(self.b.pk),self.session,result)
        result=ask(self.b,'Подтверждаю',[],self.session)
        self.b.refresh_from_db()
        self.assertIn('сохранены и проверены',result)

    def test_order(self):
        response=self.client.get('/orders/')
        for key in ['client','new_client','staff']:
            self.assertNotContains(response,'name="'+key+'"')
        self.assertEqual(self.client.post('/orders/',dict(self.data,new_client='Не сохранять')).status_code,302)
        self.assertFalse(self.b.workorders.get().display_client)
        self.assertEqual(self.b.workorders.get().debt,6000)
        execute(self.b,'order_add',dict(title='Макет',price=500))
        self.assertEqual(self.b.workorders.count(),2)

    def test_preserve(self):
        c=self.b.clients.create(name='Старое имя')
        emp=self.b.staff.create(name='Мастер')
        o=self.b.workorders.create(title='Старый',client=c,staff=emp,price=600)
        self.assertEqual(self.client.post(reverse('workorder_edit',args=[o.pk]),self.data).status_code,302)
        o.refresh_from_db()
        self.assertEqual((o.client_id,o.staff_id),(c.pk,emp.pk))
        self.assertNotContains(self.client.get('/orders/'),'Старое имя')
        self.switch(clients=True,staff=True)
        self.assertContains(self.client.get('/orders/'),'Старое имя')

    def test_modes(self):
        self.command('Включи простой ввод имени')
        self.assertEqual(mode(self.b),'manual')
        self.assertEqual(self.client.post('/orders/',dict(self.data,new_client='Анна')).status_code,302)
        self.assertFalse(self.b.clients.exists())
        self.assertEqual(self.b.workorders.get().display_client,'Анна')
        self.command('Включи клиентскую базу')
        self.assertEqual(mode(self.b),'base')
        self.command('Убери раздел Клиенты')
        self.assertEqual(mode(self.b),'off')

    def test_solo(self):
        install_table(self.b,'leads')
        self.b.refresh_from_db()
        self.command('Оставь только заказы и финансы')
        from .navigation import available
        self.assertEqual({k for k,_,_ in available(self.b)},{'workorders','finance'})
        self.assertEqual(mode(self.b),'off')
        self.assertTrue(self.b.custom_sections.exists())
        self.command('Отмени последнее изменение настроек')
        self.assertTrue(self.b.module_preferences['bookings'])

    def test_booking(self):
        url=reverse('booking_new')
        self.assertNotContains(self.client.get(url),'name="new_client_name"')
        response=self.client.post(url,dict(manual_service='Консультация',manual_duration=60,manual_price='500',
            start='2030-12-20T10:00',status='planned'))
        self.assertEqual(response.status_code,302)
        self.assertFalse(Booking.objects.get().client_name)

    def test_filters(self):
        response=self.client.get('/analytics/')
        self.assertNotContains(response,'name="client"')
        self.assertNotContains(response,'Выручка сотрудников')
        for k in ('route','deadline'):self.assertNotIn('staff',fields(self.b,k).fields)
        self.assertNotIn('product_optional',fields(self.b,'order').fields)
        self.assertContains(self.client.get('/modules/'),'name="manual_clients"')

    def test_field(self):
        self.switch(clients=True)
        self.command('Скрой поле Клиент в разделе Заказы')
        self.assertNotIn('new_client',OrderForm(business=self.b).fields)
        self.assertEqual(mode(self.b),'base')

    def test_retail(self):
        self.switch(inventory=True,sales=True)
        response=self.client.get(reverse('extended_module',args=['sales']))
        self.assertNotContains(response,'name="client"')
        self.switch(clients=True)
        self.assertContains(self.client.get(reverse('extended_module',args=['sales'])),'name="client"')

    def test_custom(self):
        from .constructor import create_section,create_field
        s=create_section(self.b,'Брифы')
        create_field(self.b,s,code='recipient',kind='client',name='Получатель',required=True)
        self.b.refresh_from_db()
        self.switch(clients=False)
        self.assertNotIn('v_recipient',RecordForm(business=self.b,section=s).fields)
        self.assertNotContains(self.client.get(reverse('custom_section',args=[s.nav_key])),'Получатель')
        self.switch(clients=True)
        self.assertIn('v_recipient',RecordForm(business=self.b,section=s).fields)

    def test_manual_settings(self):
        response=self.client.post('/modules/',dict(modules=['finance','workorders'],manual_clients='on',manual_option='1'))
        self.assertEqual(response.status_code,302)
        self.b.refresh_from_db()
        self.assertEqual(mode(self.b),'manual')
        self.assertIn('new_client',OrderForm(business=self.b).fields)
        self.assertNotIn('client',OrderForm(business=self.b).fields)

    def test_matrix(self):
        from itertools import product
        from .bookings import BookingForm
        for clients,manual,staff,services in product([True,False],repeat=4):
            self.switch(clients=clients,_manual_clients=manual,staff=staff,services=services)
            order=OrderForm(business=self.b)
            booking=BookingForm(business=self.b)
            self.assertEqual('new_client' in order.fields,clients or manual)
            self.assertEqual('new_client_name' in booking.fields,clients or manual)
            for form in (order,booking):
                self.assertEqual('staff' in form.fields,staff)
                self.assertEqual('client' in form.fields,clients)
            self.assertEqual('service' in booking.fields,services)

    def test_tasks_without_staff(self):
        from uuid import uuid4
        from .operations import perform
        for key,action in [('delivery','route'),('support','deadline')]:
            section=install_table(self.b,key)
            self.b.refresh_from_db()
            self.switch(staff=False,custom_tasks=True)
            record=section.records.create(title='Проверка')
            perform(self.b,action,dict(day='2030-01-10',amount=200,route='Адрес'),uuid4(),record.pk)
            self.assertIsNone(self.b.custom_tasks.get(record=record).staff_id)

    def test_block_required(self):
        from .ai_configuration import change
        self.switch(clients=True,passes=True)
        with self.assertRaises(ValueError):
            change(self.b,dict(changes={'clients':False}))
        self.b.refresh_from_db()
        self.assertEqual(mode(self.b),'base')
