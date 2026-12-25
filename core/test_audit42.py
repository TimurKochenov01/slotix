from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock,patch
from uuid import uuid4
import json
import os
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from . import models as m
from .ai_agent import ask
from .analytics import analytics_context
from .business_presets import install_table,TABLES
from .ai_tools import finance
from .ai_assistant import execute
from .order_payments import save_order

class ReleaseAudit(TestCase):
    def setUp(self):
        cache.clear()
        self.u=get_user_model().objects.create_user(username='audit42')
        self.client.force_login(self.u)
        self.b=m.Business.objects.create(owner=self.u,name='Дизайнер',slug='audit42',business_type='universal',setup_completed=True,lifetime=True,online_booking=False,
            module_preferences={'clients':False,'bookings':False,'services':False,'staff':False,'inventory':False,'workorders':True,'finance':True,'_features':{'workorders.payment':True,'workorders.deadline':True}})
        self.today=timezone.localdate()

    def order(self,**kw):
        return self.b.workorders.create(**dict(dict(title='Разработка логотипа',price=15000,paid=5000),**kw))

    def test_user_payment_command(self):
        r=self.order()
        session={}
        with patch.dict('sys.modules',{'groq':None}):
            result=ask(self.b,'По заказу на разработку логотипа мне доплатили ещё 3 000 рублей. Запиши оплату и скажи, сколько осталось получить.',[],session)
            self.assertIn('Остаток 7000',result)
            r.refresh_from_db();self.assertEqual(r.paid,5000)
            result=ask(self.b,'Подтверждаю',[],session)
            self.assertIn('8000',result)
            r.refresh_from_db();self.assertEqual(r.paid,8000)
            ask(self.b,'Подтверждаю',[],session)
            r.refresh_from_db();self.assertEqual(r.paid,8000)
            ask(self.b,'По заказу на разработку логотипа мне доплатили ещё 8000 рублей.',[],session)
            self.assertNotIn('ai_pending_'+str(self.b.pk),session)
        self.assertEqual(self.b.workorders.count(),1)

    def test_payment_preview_stale(self):
        r=self.order()
        session={}
        ask(self.b,'По заказу на разработку логотипа мне доплатили 1000 рублей.',[],session)
        self.assertIn('ai_pending_'+str(self.b.pk),session)
        execute(self.b,'order_update',dict(id=r.pk,paid_add=500))
        response=ask(self.b,'Подтверждаю',[],session)
        self.assertIn('изменилась',response)
        r.refresh_from_db();self.assertEqual(r.paid,5500)

    def test_finance_report(self):
        r=self.order()
        values=finance(self.b,dict(period='today'))
        self.assertEqual(Decimal(values['revenue']),5000)
        self.assertEqual(Decimal(values['expected']),10000)
        self.assertEqual(Decimal(values['order_outstanding']),10000)
        self.assertNotIn('payroll_debt',values);self.assertNotIn('supplier_debt',values)
        self.assertEqual(Decimal(values['debt']),0)

    def test_manual_payment_and_completion_across_days(self):
        yesterday=self.today-timedelta(days=1)
        r=m.WorkOrder(business=self.b,title='Логотип',price=Decimal(15000),paid=Decimal(5000),day=yesterday,status='work')
        with patch('core.order_payments.timezone.localdate',return_value=yesterday):save_order(r)
        url=reverse('workorder_edit',args=[r.pk])
        response=self.client.post(url,dict(title=r.title,price=15000,paid=8000,day=yesterday.isoformat(),status='work',deadline=''))
        self.assertEqual(response.status_code,302)
        r.refresh_from_db()
        self.assertEqual(r.paid,8000)
        self.assertEqual(list(r.order_payments.values_list('amount',flat=True)),[Decimal(5000),Decimal(3000)])
        execute(self.b,'order_update',dict(id=r.pk,done=True))
        today=analytics_context(self.b,dict(period='today'))
        prev=analytics_context(self.b,dict(period='yesterday'))
        self.assertEqual(today['revenue'],3000)
        self.assertEqual(prev['revenue'],5000)
        self.assertEqual(today['debt'],7000)
        execute(self.b,'order_update',dict(id=r.pk,paid_add=7000))
        self.assertEqual(analytics_context(self.b,dict(period='today'))['revenue'],10000)

    def test_old_paid_is_not_duplicated(self):
        r=self.order(day=self.today-timedelta(days=1))
        execute(self.b,'order_update',dict(id=r.pk,paid_add=3000))
        r.refresh_from_db()
        self.assertEqual(r.order_payments.filter(legacy=True).get().amount,5000)
        self.assertEqual(analytics_context(self.b,dict(period='today'))['revenue'],3000)
        self.assertEqual(analytics_context(self.b,dict(period='yesterday'))['revenue'],5000)

    def test_solo_model_overselects(self):
        from .setup_planner import ask_model
        text='Я дизайнер-фрилансер, работаю один. Мне нужны заказы, учёт оплат, задолженностей, расходов и финансовая аналитика. Настрой CRM под мой бизнес.'
        fake=MagicMock()
        fake.__enter__.return_value.read.return_value=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(dict(presets=['solo'],modules=['staff','bookings','clients'],features=['workorders.payment'],reply='Готово'))))])).encode()
        with patch.dict(os.environ,{'GROQ_API_KEY':'not-real'}),patch('core.setup_planner.urlopen',return_value=fake):
            plan,_=ask_model(self.u,[dict(role='user',content=text)],None)
        self.assertEqual(set(plan['keys']),{'workorders','finance'})

    def populate(self):
        b=self.b
        customer=b.clients.create(name='Клиент')
        staff=b.staff.create(name='Сотрудник')
        svc=m.Service.objects.create(business=b,name='Услуга',duration=60,price=100)
        product=b.stock_products.create(name='Товар',quantity=20,cost=10,retail_price=30)
        order=self.order(client=customer,staff=staff)
        m.Project.objects.create(business=b,order=order,name='Проект')
        m.LoyaltyAccount.objects.create(client=customer)
        t=timezone.now()
        booking=m.Booking.objects.create(business=b,client=customer,staff=staff,service=svc,start=t,end=t+timedelta(hours=1),duration=60,price=100,status='done')
        m.BookingPayment.objects.create(booking=booking,amount=100,method='cash',token=uuid4().hex)
        group=m.GroupSession.objects.create(business=b,name='Группа',trainer=staff,start=t,end=t+timedelta(hours=1),capacity=5,price=100)
        participant=m.GroupParticipant.objects.create(session=group,client=customer,price=100)
        from .group_payments import pay
        pay(participant,Decimal(50),'cash')
        b.module_preferences.update(clients=True,staff=True,inventory=True,sales=True)
        b.save()
        from .retail import create_receipt
        create_receipt(b,[(product.pk,2,Decimal(30))],customer,Decimal(60),'cash',uuid4().hex)
        receipt=m.RetailReceipt.objects.get(business=b)
        section=install_table(b,'leads')
        r=section.records.create(title='Сделка',status=section.statuses.first())
        m.Operation.objects.create(business=b,record=r,key='order:1',title='Заказ',action='order',order=order)
        return booking.pk,order.pk,receipt.pk,participant.pk

    def test_delete_populated_workspace(self):
        ids=self.populate()
        other=m.Business.objects.create(owner=self.u,name='Вторая',slug='keep42',setup_completed=True,lifetime=True)
        keep=other.workorders.create(title='Сохранить',price=10)
        response=self.client.post(reverse('delete_workspace',args=[self.b.pk]),dict(confirmation=self.b.name))
        self.assertEqual(response.status_code,302)
        self.assertFalse(m.Business.objects.filter(pk=self.b.pk).exists())
        self.assertFalse(m.Booking.objects.filter(pk=ids[0]).exists())
        self.assertFalse(m.WorkOrder.objects.filter(pk=ids[1]).exists())
        self.assertFalse(m.RetailReceipt.objects.filter(pk=ids[2]).exists())
        self.assertTrue(m.WorkOrder.objects.filter(pk=keep.pk).exists())
        from django.db import connection
        with connection.cursor() as c:
            c.execute('SELECT COUNT(*) FROM core_group_payment WHERE participant_id=%s',[ids[3]])
            self.assertEqual(c.fetchone()[0],0)

    def test_delete_confirmation_and_cross_link(self):
        c=self.b.clients.create(name='Защищённый клиент')
        url=reverse('delete_workspace',args=[self.b.pk])
        self.assertContains(self.client.post(url,dict(confirmation='другое имя')),'Название не совпадает')
        owner=get_user_model().objects.create_user(username='other42')
        other=m.Business.objects.create(owner=owner,name='Чужая',slug='cross42',setup_completed=True,lifetime=True)
        keep=other.workorders.create(title='Чужой заказ',price=10,client=c)
        self.assertContains(self.client.post(url,dict(confirmation=self.b.name)),'Изменения отменены')
        self.assertTrue(m.Client.objects.filter(pk=c.pk).exists())
        self.assertTrue(m.WorkOrder.objects.filter(pk=keep.pk).exists())
        self.client.force_login(owner)
        self.assertEqual(self.client.post(url,dict(confirmation=self.b.name)).status_code,404)

    def test_every_template_crud_via_web(self):
        b=self.b
        for key in TABLES:
            with self.subTest(section=key):
                s=install_table(b,key);b.refresh_from_db()
                stages=list(s.statuses.all())
                url=reverse('custom_section',args=[s.nav_key])
                new=reverse('custom_record_new',args=[s.nav_key])
                self.assertContains(self.client.get(new),'Сохранить')
                response=self.client.post(new,dict(title='Тест '+key,status=stages[0].pk))
                self.assertEqual(response.status_code,302,response.context and response.context.get('error'))
                r=s.records.get()
                edit=reverse('custom_record',args=[s.nav_key,r.pk])
                response=self.client.post(edit,dict(title='Обновлено '+key,status=stages[-1].pk))
                self.assertEqual(response.status_code,302,response.context and response.context.get('error'))
                self.assertContains(self.client.get(url,dict(q='Обновлено')),'Обновлено '+key)
                self.assertNotContains(self.client.get(url,dict(q='несуществующий')),'Обновлено '+key)
                self.assertEqual(self.client.post(url,dict(action='archive',pk=r.pk)).status_code,302)
                r.refresh_from_db();self.assertTrue(r.archived)
                self.assertNotContains(self.client.get(url),'Обновлено '+key)
                self.assertEqual(self.client.post(url,dict(action='restore',pk=r.pk)).status_code,302)
                self.assertContains(self.client.get(url),'Обновлено '+key)

    def test_every_template_via_ai_tools(self):
        from .ai_constructor import execute as constructor
        for key in TABLES:
            with self.subTest(section=key):
                s=install_table(self.b,key)
                self.b.refresh_from_db()
                args={'section_id':s.pk,'title':'AI '+key,'status_id':s.statuses.first().pk}
                row=constructor(self.b,'constructor_record_create',args)
                self.assertEqual(row['title'],'AI '+key)
                row=constructor(self.b,'constructor_record_update',{'section_id':s.pk,'id':row['id'],'title':'AI изменён '+key,'status_id':s.statuses.last().pk})
                self.assertEqual(row['title'],'AI изменён '+key)
                self.assertEqual(constructor(self.b,'constructor_records',{'section_id':s.pk,'search':'AI изменён'})['count'],1)

    def mocked_groq(self):
        from types import SimpleNamespace,ModuleType
        module=ModuleType('groq')
        module.BadRequestError=type('BadRequestError',(Exception,),{})
        module.NotFoundError=type('NotFoundError',(Exception,),{})
        module.RateLimitError=type('RateLimitError',(Exception,),{})
        module.Groq=MagicMock()
        client=module.Groq.return_value
        client.models.list.return_value=SimpleNamespace(data=[SimpleNamespace(id=x) for x in ('openai/gpt-oss-120b','qwen/qwen3.8-27b','openai/gpt-oss-20b')])
        rate=module.RateLimitError('rate limit')
        rate.response=SimpleNamespace(headers={'retry-after':'120'})
        return module,client.chat.completions.create,rate

    def test_groq_fallback(self):
        from types import SimpleNamespace
        fake,call,rate=self.mocked_groq()
        def output(text):
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])
        call.side_effect=[rate,output('not JSON'),output(json.dumps({'steps':[{'action':'order_add','args':{'title':'Дизайн макета','price':15000,'paid':5000}}],'reply':''}))]
        with patch.dict('sys.modules',{'groq':fake}),patch.dict(os.environ,{'GROQ_API_KEY':'test-only'}):
            result=ask(self.b,'Возьми на себя учёт проекта по дизайну макета за пятнадцать тысяч, аванс пять тысяч.',[],{})
        self.assertIn('Готово',result)
        order=self.b.workorders.get()
        self.assertEqual(order.paid,5000)
        self.assertEqual(order.order_payments.get().amount,5000)
        self.assertEqual(call.call_count,3)
        self.assertGreater(cache.get('slotix:groq:cooldown:openai/gpt-oss-120b'),timezone.now().timestamp())

    def test_groq_all_limited_no_writes(self):
        fake,call,rate=self.mocked_groq()
        call.side_effect=rate
        with patch.dict('sys.modules',{'groq':fake}),patch.dict(os.environ,{'GROQ_API_KEY':'test-only'}):
            result=ask(self.b,'Возьми на себя учёт проекта по дизайну макета за пятнадцать тысяч.',[],{})
            self.assertIn('Лимиты Groq',result)
            self.assertIn('Изменения не выполнены',result)
            self.assertEqual(call.call_count,3)
            ask(self.b,'Попробуй создать новый проект за пятнадцать тысяч.',[],{})
            self.assertEqual(call.call_count,3)
        self.assertFalse(self.b.workorders.exists())

    def test_setup_followup_keeps_requested_other_sections(self):
        from .setup_planner import ask_model,build
        current=build({'modules':['workorders','finance','inventory']})
        fake=MagicMock()
        fake.__enter__.return_value.read.return_value=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(dict(modules=['workorders','finance','inventory'],reply='Готово'))))])).encode()
        history=[dict(role='user',content='Мне нужны склад и заказы.'),dict(role='assistant',content='Подготовлена конфигурация.'),dict(role='user',content='Работаю один, нужен учёт оплат по заказам.')]
        with patch.dict(os.environ,{'GROQ_API_KEY':'not-real'}),patch('core.setup_planner.urlopen',return_value=fake):
            plan,_=ask_model(self.u,history,current)
        self.assertEqual(set(plan['keys']),{'workorders','finance','inventory'})

    def test_report_card_labels_and_money(self):
        from .ai_display import cards
        self.order()
        c=cards([{'action':'finance_report','result':finance(self.b,dict(period='today'))}])[0]['rows'][0]['fields']
        fields={v['label']:v['value'] for v in c}
        self.assertEqual(fields['Остаток по всем заказам'],'10 000 ₽')
        self.assertEqual(fields['Долг по завершённым операциям'],'0 ₽')
        self.assertNotIn('Долг по зарплате',fields)
        self.assertEqual(fields['Оплаченные расходы'],'0 ₽')
