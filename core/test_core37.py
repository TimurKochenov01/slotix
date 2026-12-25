from django.test import TestCase,RequestFactory
from django.contrib.auth import get_user_model
from django.urls import reverse
from . import models as m,bridges
from .ai_agent import ask
from .bookings import booking_context
from .analytics import analytics_context
from .shell import shell

class Core37(TestCase):
    def setUp(self):
        u=get_user_model().objects.create_user(username='core37')
        self.client.force_login(u)
        self.b=b=m.Business.objects.create(owner=u,name='Slot',slug='core37',business_type='universal',
            lifetime=True,setup_completed=True,module_preferences=dict.fromkeys(
                'clients staff workorders custom_tasks stockdocs sales inventory finance'.split(),True))
        self.s=s=b.custom_sections.create(name='Мастерская')
        self.p=b.stock_products.create(name='Изделие',quantity=5,cost=10,retail_price=40)
        self.mat=b.stock_products.create(name='Сырьё',quantity=7,cost=4)
        for k,kind in dict(product='product',material='product',amount='money',units='number',used='number',staff='staff',client='client').items():
            s.fields.create(name=k,kind=kind,code=k)
        self.r=s.records.create(title='Партия',values=dict(product=self.p.pk,material=self.mat.pk,amount='40',units=2,used=3))
        self.url=reverse('custom_record',args=[s.nav_key,self.r.pk])
    def config(self,mode,extra=None):
        data={x:x for x in bridges.MODES[mode][2].split() if x not in ('staff','client')}
        bridges.configure(self.b,self.s,dict(data,mode=mode,**(extra or {})))
        preview=bridges.preview(self.b,self.r)
        self.assertIn('token',preview,preview)
        return preview['token']
    def send(self,token):
        return bridges.execute(self.b,self.s.nav_key,self.r.pk,token)
    def test_sale(self):
        token=self.config('sale')
        self.assertContains(self.client.get(self.url),'Подтвердить операцию')
        result=self.client.post(self.url,{'transfer':token},follow=True)
        self.assertContains(result,'Чек №')
        self.p.refresh_from_db()
        self.assertEqual(self.p.quantity,3)
        self.assertEqual(m.RetailPayment.objects.get().amount,80)
        with self.assertRaises(ValueError): self.send(token)
        self.assertEqual(m.RetailReceipt.objects.count(),1)
        value=analytics_context(self.b,{'period':'today'})['revenue']
        self.assertEqual(value,80)
        self.assertEqual(booking_context(RequestFactory().get('/'),self.b)['today_revenue'],value)
    def test_schema_and_expense(self):
        url=reverse('custom_schema',args=[self.s.nav_key])
        self.assertContains(self.client.get(url),'Связь с другими разделами')
        self.assertEqual(self.client.post(url,{'action':'bridge','mode':'expense','amount':'amount'}).status_code,302)
        self.b.refresh_from_db()
        op=self.send(bridges.preview(self.b,self.r)['token'])
        self.assertEqual(op.expense.amount,40)
        self.assertContains(self.client.post(reverse('expenses'),{'delete':op.expense_id}),'защищён')
    def test_task(self):
        op=self.send(self.config('task'))
        self.assertEqual(self.r.tasks.get().pk,op.data['task'])
        self.assertContains(self.client.get(self.url),'Задача №')
    def test_order(self):
        self.r.values.update(staff=self.b.staff.create(name='Мастер').pk,client=self.b.clients.create(name='Гость').pk)
        self.r.save()
        op=self.send(self.config('order',{'staff':'staff','client':'client'}))
        self.assertEqual(op.order.staff.name,'Мастер')
        self.assertEqual(op.order.client.name,'Гость')
        self.assertContains(self.client.get(self.url),'Заказ №')
    def test_purchase(self):
        self.send(self.config('purchase'))
        self.assertEqual(self.b.stock_documents.get().total,80)
        self.p.refresh_from_db()
        self.assertEqual(self.p.quantity,7)
    def test_production(self):
        self.send(self.config('production'))
        self.assertEqual(self.b.stock_documents.get().total,12)
        self.mat.refresh_from_db()
        self.assertEqual(self.mat.quantity,4)
        self.assertContains(self.client.get(self.url),'Документ №')
    def test_no_partial_document(self):
        self.mat.quantity=1
        self.mat.save()
        with self.assertRaises(ValueError): self.send(self.config('production'))
        self.assertFalse(self.b.stock_documents.exists())
        self.assertFalse(m.Operation.objects.exists())
    def test_stale(self):
        token=self.config('sale')
        self.p.quantity=2
        self.p.save()
        with self.assertRaises(ValueError): self.send(token)
        self.assertFalse(m.RetailReceipt.objects.exists())
    def test_foreign(self):
        token=self.config('sale')
        b=m.Business.objects.create(owner=self.b.owner,name='Other',slug='other37',setup_completed=True,lifetime=True)
        with self.assertRaises(ValueError): bridges.execute(b,self.s.nav_key,self.r.pk,token)
    def test_local(self):
        line='Добавь на склад: 15 банок Coca Cola 0,33 - 100 рублей/шт\n15 банок Sprite 0,33 - 100 рублей/шт\n10 бутылок 0,5 Puply - 130 рублей/шт\n10 бутылок пиво Bud 0,5 - 150 рублей/шт'
        def chat(text): return self.client.post('/ai/',{'message':text},follow=True)
        self.assertContains(chat(line),'Цены розничные')
        self.assertEqual(self.b.stock_products.count(),2)
        self.assertContains(chat('Подтверждаю'),'Пополнение склада')
        self.assertEqual(self.b.stock_products.count(),6)
        self.assertEqual(m.StockMovement.objects.count(),4)
        self.assertIn('Sprite',ask(self.b,'Покажи остатки на складе',[],{}))
        self.assertIn('Выручка',ask(self.b,'Расчитай выручку за сегодня',[],{}))
    def test_disabled(self):
        self.b.module_preferences['inventory']=False
        self.b.save()
        self.assertIn('Подключить',ask(self.b,'Добавь на склад: 1 Cola - 100',[],{}))
    def test_navigation(self):
        self.config('purchase')
        menu=dict(shell(self.b)['menu_groups'])
        self.assertEqual(len(menu['Управление']),1)
        self.assertIn(self.s.nav_key,[i['key'] for i in menu['Товары и склад']])
    def test_batch_conflict(self):
        session={}
        ask(self.b,'Добавь на склад: 2 шт Изделие — 40',[],session)
        self.p.quantity=3
        self.p.save()
        self.assertIn('изменились',ask(self.b,'подтверждаю',[],session))
        self.assertFalse(m.StockMovement.objects.exists())
    def test_menu_dependencies(self):
        self.client.post('/modules/',{'modules':['sales','hourly','groups'],'navigation':['sales'],'layout_version':'2','home_navigation':['sales','inventory']})
        self.b.refresh_from_db()
        for k in ('rooms','staff','clients','inventory'): self.assertTrue(self.b.module_preferences[k])
        self.assertEqual(self.b.module_preferences['_home_navigation'],['inventory'])
    def test_batch_bad_line(self):
        session={}
        result=ask(self.b,'Добавь на склад: 2 шт Изделие — 40\n???',[],session)
        self.assertIn('Строка 2',result)
        self.assertFalse(session)
