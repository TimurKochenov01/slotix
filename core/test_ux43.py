from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from . import models as m
from .client_balances import balances, outstanding_totals
from .group_payments import pay
from .ai_agent import ask

class QualityTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='quality43')
        self.client.force_login(self.user)
        self.b=m.Business.objects.create(owner=self.user,name='QA43',slug='quality43',business_type='universal',
            setup_completed=True,lifetime=True,module_preferences={**{k:True for k in ('clients','bookings','services','finance','groups','passes','staff','rooms','hourly','visits','inventory','sales','orders','vehicles','loyalty','payroll','workorders')},
            '_features':{'workorders.payment':True,'workorders.deadline':True,'finance.debts':True}})
        self.select(self.b)
        self.today=timezone.localdate()
    def select(self,b):
        session=self.client.session;session['active_business_id']=b.pk;session.save()
    def test_paginate_orders_financial_totals_and_search(self):
        m.WorkOrder.objects.bulk_create([m.WorkOrder(business=self.b,title=f'Ёлка {i:03}',price=100,paid=25,day=self.today) for i in range(85)])
        r=self.client.get('/orders/',{'q':'ёлКА','payment':'partial','page':2})
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.context['orders']),40)
        p=r.context['order_pager']
        self.assertEqual((p['count'],p['number'],p['pages']),(85,2,3))
        self.assertIn('payment=partial',p['next'])
        self.assertEqual(r.context['paid_total'],2125)
        self.assertEqual(r.context['debt_total'],6375)
        r=self.client.get('/orders/',{'page':3})
        self.assertEqual(len(r.context['orders']),5)
        self.assertContains(r,'_origin_workspace')
    def test_stock_search_and_summary(self):
        m.StockProduct.objects.bulk_create([m.StockProduct(business=self.b,name=f'СтЁл {i:03}',quantity=2,cost=10,retail_price=20) for i in range(85)])
        r=self.client.get('/stock/',{'q':'стел','page':3})
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.context['products']),5)
        self.assertEqual(r.context['stock_pager']['count'],85)
        self.assertEqual(r.context['stock_cost'],1700)
        self.assertEqual(r.context['stock_value'],3400)
        r=self.client.get('/stock/',{'q':'083'})
        self.assertEqual(r.context['stock_pager']['count'],1)
        self.assertEqual(r.context['stock_cost'],1700)
    def test_client_pages(self):
        m.Client.objects.bulk_create([m.Client(business=self.b,name=f'СемЁн {i:03}') for i in range(85)])
        r=self.client.get('/',{'q':'семен','client_page':2})
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.context['clients']),40)
        self.assertEqual(r.context['client_pager']['count'],85)
        self.assertTrue(r.context['client_pager']['next'].endswith('#clients'))
    def test_workspace_switch_aborts_stale_form(self):
        other=m.Business.objects.create(owner=self.user,name='Other',slug='quality43-other',business_type='universal',setup_completed=True,lifetime=True,module_preferences=self.b.module_preferences)
        old=m.WorkOrder.objects.create(business=self.b,title='Original',price=100)
        self.select(other)
        response=self.client.post('/orders/',{'_origin_workspace':self.b.pk,'title':'Wrong business','price':100,'paid':0,'day':self.today,'status':'new'})
        self.assertEqual(response.status_code,409)
        self.assertFalse(other.workorders.exists())
        self.assertEqual(self.b.workorders.count(),1)
        self.assertEqual(self.client.get(f'/orders/{old.pk}/').status_code,404)
    def test_solo_home_and_order_page(self):
        self.b.module_preferences={'bookings':False,'clients':False,'services':False,'staff':False,'workorders':True,'finance':True,'_features':{'workorders.payment':True}}
        self.b.save(update_fields=['module_preferences'])
        r=self.client.get('/')
        self.assertContains(r,'/orders/?new=1')
        r=self.client.get('/orders/?new=1')
        self.assertTrue(r.context['open_new'])
        self.assertNotIn('new_client',r.context['form'].fields)
        self.assertNotIn('staff',r.context['form'].fields)
    def test_batched_balances_match_ledger(self):
        person=self.b.clients.create(name='Должник')
        other=self.b.clients.create(name='Без долга')
        for status,price,paid in [('done',100,20),('work',200,30),('cancelled',300,40),('done',20,20)]:
            self.b.workorders.create(client=person,title=status,price=price,paid=paid,status=status)
        now=timezone.now()
        service=self.b.services.create(name='Услуга',price=400,duration=60)
        staff=self.b.staff.create(name='Мастер')
        booking=m.Booking.objects.create(business=self.b,client=person,service=service,staff=staff,start=now,end=now+timedelta(hours=1),price=400,duration=60,status='done')
        m.BookingPayment.objects.create(booking=booking,amount=20)
        g=m.GroupSession.objects.create(business=self.b,trainer=staff,name='Занятие',start=now,end=now+timedelta(hours=1),capacity=4,price=200)
        p=m.GroupParticipant.objects.create(session=g,client=person,price=200)
        pay(p,D(50))
        expected=balances(self.b,person)
        with CaptureQueriesContext(connection) as queries:
            result=outstanding_totals(self.b,self.b.clients.all())
        self.assertEqual(tuple(result[person.pk]),(expected['account_debt'],expected['account_expected']))
        self.assertNotIn(other.pk,result)
        self.assertLess(len(queries),40)
        r=self.client.get('/analytics/?period=today')
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.context['debts40_total'],expected['account_debt'])
    def test_local_reads_work_without_groq(self):
        self.b.workorders.create(title='Логотип',price=100)
        self.b.clients.create(name='Анна')
        with patch.dict('sys.modules',{'groq':None}):
            self.assertIn('Логотип',ask(self.b,'Покажи заказы',[],{}))
            self.assertIn('Анна',ask(self.b,'Покажи список клиентов',[],{}))
    def test_expired_workspace_cannot_edit_client(self):
        person=self.b.clients.create(name='До изменения')
        self.b.lifetime=False
        self.b.trial_until=timezone.now()-timedelta(days=1)
        self.b.save(update_fields=['lifetime','trial_until'])
        r=self.client.post(f'/clients/{person.pk}/edit/',{'name':'Изменён','_origin_workspace':self.b.pk})
        self.assertEqual(r.status_code,302)
        person.refresh_from_db()
        self.assertEqual(person.name,'До изменения')
    def test_protected_client_deletion_feedback(self):
        person=self.b.clients.create(name='Покупатель')
        self.b.workorders.create(client=person,title='Заказ',price=100)
        r=self.client.post(f'/clients/{person.pk}/delete/',{'_origin_workspace':self.b.pk},follow=True)
        self.assertTrue(self.b.clients.filter(pk=person.pk).exists())
        self.assertContains(r,'Данные сохранены')
    def test_csrf_and_cross_crm_record_access(self):
        from django.test import Client
        other=m.Business.objects.create(owner=get_user_model().objects.create_user(username='qa43-foreign'),slug='foreign43',name='Foreign',business_type='universal',setup_completed=True)
        person=other.clients.create(name='Чужой')
        c=Client(enforce_csrf_checks=True)
        c.force_login(self.user)
        s=c.session;s['active_business_id']=self.b.pk;s.save()
        self.assertEqual(c.get(f'/clients/{person.pk}/').status_code,404)
        self.assertEqual(c.post(f'/clients/{person.pk}/delete/',{'_origin_workspace':self.b.pk}).status_code,403)
        c.get('/')
        token=c.cookies['csrftoken'].value
        self.assertEqual(c.post(f'/clients/{person.pk}/delete/',{'_origin_workspace':self.b.pk,'csrfmiddlewaretoken':token}).status_code,404)
        self.assertTrue(other.clients.filter(pk=person.pk).exists())
    def test_all_presets_menu_routes(self):
        from .business_presets import PRESETS
        from .setup_planner import build
        from .onboarding import install
        from .shell import shell
        from html.parser import HTMLParser
        class Audit(HTMLParser):
            def __init__(self):
                super().__init__();self.ids=set();self.duplicates=set()
            def handle_starttag(self,tag,attrs):
                value=dict(attrs).get('id')
                if value:
                    if value in self.ids:self.duplicates.add(value)
                    self.ids.add(value)
        for name in PRESETS:
            with self.subTest(preset=name):
                b=install(self.user,None,dict(plan=build(dict(presets=[name])),name=name,slug='qa43-'+name,color='#6554E8'))
                self.select(b)
                urls={x['url'].split('#')[0] for _,links in shell(b)['menu_groups'] for x in links}
                urls.update(('/','/ai/','/appearance/'))
                for path in sorted(urls):
                    with self.subTest(route=path):
                        r=self.client.get(path)
                        self.assertEqual(r.status_code,200)
                        doc=Audit();doc.feed(r.content.decode())
                        self.assertFalse(doc.duplicates,doc.duplicates)
    def test_completed_work_pagination_keeps_period_totals(self):
        from django.urls import reverse
        self.b.module_preferences['completed_work']=True
        self.b.save(update_fields=['module_preferences'])
        m.WorkOrder.objects.bulk_create([m.WorkOrder(business=self.b,title=f'Работа {i}',price=10,paid=3,day=self.today,completed_on=self.today,status='done') for i in range(85)])
        r=self.client.get(reverse('completed_work'),{'period':'today','page':3})
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.context['orders']),5)
        self.assertEqual(r.context['order_pager']['count'],85)
        self.assertEqual(r.context['total'],850)
        self.assertEqual(r.context['paid'],255)
        self.assertEqual(r.context['debt'],595)
