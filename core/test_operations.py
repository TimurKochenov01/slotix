from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from uuid import uuid4
from datetime import date
from . import models as m
from .operations import perform,tick
from .business_presets import apply_preset
from .constructor import persist_record
from .retail import change_receipt
from .ai_agent import run,preview
from .analytics import analytics_context

class Tests(TestCase):
    def setUp(self):
        user=get_user_model().objects.create_user(username='shop')
        self.client.force_login(user)
        self.b=m.Business.objects.create(owner=user,name='Shop',slug='shop',setup_completed=True,lifetime=True,business_type='universal',module_preferences={k:True for k in 'outlets workorders clients staff payroll inventory sales custom_tasks finance'.split()})
        apply_preset(self.b,'agency')
        self.b.refresh_from_db()
        self.s=self.b.custom_sections.get(template_key='preset:leads')
        self.r=persist_record(self.b,self.s,{'title':'Договор'})
        self.p=self.b.stock_products.create(name='A',quantity=10,cost=5,retail_price=12)
    def test_move_sell_return(self):
        b=self.b
        o=perform(b,'outlet',{'name':'Центр'},uuid4()).outlet
        d={'product':self.p.pk,'quantity':6,'target':o.pk}
        perform(b,'move',d,uuid4())
        with self.assertRaises(ValueError): perform(b,'move',d,uuid4())
        op=perform(b,'sell',{'product':self.p.pk,'quantity':3,'branch':o.pk,'method':'cash'},uuid4())
        self.assertEqual(m.BinBalance.objects.get().quantity,3)
        change_receipt(b,op.receipt_id,'return',0,'cash',str(uuid4()))
        self.p.refresh_from_db()
        self.assertEqual((self.p.quantity,m.BinBalance.objects.get().quantity),(4,6))
        self.assertEqual(self.client.get('/operations/').status_code,200)
    def test_cycle(self):
        today=timezone.localdate()
        perform(self.b,'cycle',{'day':today,'period':'1','amount':25},uuid4(),self.r.pk)
        tick(self.b,today)
        self.assertEqual(self.b.workorders.count(),1)
        perform(self.b,'stop',{},uuid4(),self.r.pk)
        tick(self.b,date(today.year+1,1,1))
        self.assertEqual(self.b.workorders.count(),1)
    def test_order_profit(self):
        d={'amount':100,'product_optional':self.p.pk,'units':2}
        o=perform(self.b,'order',d,uuid4(),self.r.pk).order
        with self.assertRaises(ValueError): perform(self.b,'order',d,uuid4(),self.r.pk)
        o.status='done';o.completed_on=timezone.localdate();o.save()
        ctx=analytics_context(self.b,{'period':'today'})
        self.assertEqual(ctx['spent'],10)
        self.assertEqual(ctx['cash_expenses'],0)
    def test_pay(self):
        s=self.b.custom_sections.get(template_key='preset:time')
        employee=self.b.staff.create(name='Работник')
        r=persist_record(self.b,s,{'title':'Смена','status':s.statuses.last().pk,'v_staff':employee.pk,'v_day':'2026-12-01','v_rate':200,'v_hours':8})
        perform(self.b,'hours',{},uuid4(),r.pk)
        self.assertEqual(m.PayrollAccrual.objects.get().amount,1600)
    def test_documents_and_tasks(self):
        path=f'/operations/{self.r.pk}/'
        self.assertContains(self.client.get(path),'Сформировать документ')
        d={'action':'paper','paper':'Счёт','amount':'30','party':'Покупатель','note':'Доставка','day':'2027-05-01','token':str(uuid4())}
        self.assertEqual(self.client.post(path,d).status_code,302)
        op=m.Operation.objects.get(action='paper')
        self.assertContains(self.client.get(f'/operations/print/{op.pk}/'),'Покупатель')
        path=f'/operations/report/{self.s.nav_key}/'
        self.assertContains(self.client.get(path),'Группировка')
        self.client.post(path,{'tasks':'Один\nДва','op':'gt','field':self.s.fields.get(code='budget').pk,'value':'10'})
        r=persist_record(self.b,self.s,{'title':'Продажа','v_budget':'50'})
        self.assertEqual(r.tasks.count(),2)
    def test_excel(self):
        url='/custom/'+self.s.nav_key+'/'
        result=self.client.get(url+'?export=xlsx')
        self.assertTrue(result.content.startswith(b'PK'))
        response=self.client.post(url,{'action':'import','csv':SimpleUploadedFile('data.xlsx',result.content)})
        self.assertEqual(response.status_code,302)
        self.assertEqual(self.s.records.count(),2)
    def test_assistant(self):
        a={'action':'outlet','values':{'name':'Второй'}}
        self.assertIn('Второй',preview([{'action':'business_operation','args':a}],self.b))
        run(self.b,'business_operation',a)
        self.assertEqual(run(self.b,'outlet_list',{})['count'],1)
    def test_individual_section_and_operations(self):
        self.client.post('/constructor/',{'action':'table','table':'delivery'})
        s=self.b.custom_sections.get(template_key='preset:delivery')
        r=persist_record(self.b,s,{'title':'Доставка'})
        staff=self.b.staff.create(name='Курьер')
        perform(self.b,'route',dict(staff=staff.pk,day='2027-02-02',route='Склад → дом',amount=200),uuid4(),r.pk)
        perform(self.b,'cost',dict(amount=80,note='Бензин'),uuid4(),r.pk)
        self.assertEqual(self.b.expenses.get().amount,80)
        self.assertEqual(r.tasks.get().staff,staff)
        perform(self.b,'message',dict(author='Клиент',note='На месте'),uuid4(),r.pk)
        self.assertContains(self.client.get(f'/operations/{r.pk}/'),'На месте')
    def test_other_business_and_duplicate(self):
        b=self.b
        other=m.Business.objects.create(owner=b.owner,name='Не эта',slug='other',setup_completed=True,lifetime=True)
        o=m.Outlet.objects.create(business=other,name='Другой склад')
        with self.assertRaises(ValueError): perform(b,'move',dict(product=self.p.pk,target=o.pk,quantity=1),uuid4())
        token=uuid4()
        perform(b,'cost',dict(amount=10,note='Курьер'),token,self.r.pk)
        with self.assertRaises(ValueError): perform(b,'cost',dict(amount=10,note='Курьер'),token,self.r.pk)
        self.assertEqual(b.expenses.count(),1)
    def test_maintenance(self):
        perform(self.b,'asset',dict(life=12,service=30,amount=1200,day='2025-01-01'),uuid4(),self.r.pk)
        self.r.tasks.update(done=True)
        tick(self.b,date(2025,2,1))
        self.assertEqual(self.r.tasks.filter(done=False).count(),1)
        self.assertContains(self.client.get(f'/operations/{self.r.pk}/'),'Остаточная стоимость')
    def test_auto_order(self):
        status=self.s.statuses.first()
        self.client.post(f'/operations/report/{self.s.nav_key}/',{'status':status.pk,'tasks':'Согласовать','op':'eq','price':self.s.fields.get(code='budget').pk})
        r=persist_record(self.b,self.s,{'title':'Заявка','v_budget':25,'status':status.pk})
        self.assertEqual(m.Operation.objects.get(record=r,action='order').order.price,25)
