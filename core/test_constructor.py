from decimal import Decimal
from uuid import uuid4
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from . import models as m
from .constructor import create_section,create_field,persist_record,formula_value,dashboard_cards
from .business_presets import apply_preset,PRESETS
from .navigation import available,home_keys,selected_keys
from .stock_documents import post_document
from .analytics import analytics_context
from .ai_agent import ask,run
from .ai_configuration import change
from .retail import create_receipt

class ConstructorTests(TestCase):
    def setUp(self):
        self.owner=get_user_model().objects.create_user(username='constructor-owner')
        self.b=m.Business.objects.create(owner=self.owner,name='Компания',slug='constructor',business_type='universal',
            setup_completed=True,lifetime=True,module_preferences={'inventory':True,'stockdocs':True,'finance':True,'clients':True,'sales':True})
        self.c=m.Client.objects.create(business=self.b,name='Клиент')
        self.client.force_login(self.owner)

    def section(self,name='Сметы'):
        return create_section(self.b,name)

    def url(self,s): return reverse('custom_section',args=[s.nav_key])

    def test_create_custom_section_and_nav(self):
        response=self.client.post('/constructor/',{'action':'create','name':'Объекты','description':'Стройка'})
        self.assertEqual(response.status_code,302)
        s=self.b.custom_sections.get()
        self.b.refresh_from_db()
        self.assertIn(s.nav_key,home_keys(self.b))
        self.assertIn(s.nav_key,{k for k,_,_ in available(self.b)})
        self.assertContains(self.client.get('/'),self.url(s))
        self.assertContains(self.client.get('/modules/'),s.nav_key)
        change(self.b,{'changes':{s.nav_key:False}})
        self.b.refresh_from_db()
        self.assertNotIn(s.nav_key,home_keys(self.b))
        self.assertEqual(self.client.get(self.url(s)).status_code,404)

    def test_typed_fields_and_formula_dashboard(self):
        s=self.section()
        create_field(self.b,s,name='Количество',code='qty',kind='number',required=True)
        create_field(self.b,s,name='Цена',code='rate',kind='money',required=True)
        f=create_field(self.b,s,name='Итого',code='total',kind='formula',expression='qty * rate')
        create_field(self.b,s,name='Клиент',code='client',kind='client')
        create_field(self.b,s,name='Да',code='flag',kind='boolean')
        create_field(self.b,s,name='Дата',code='event_date',kind='date')
        data={'title':'Объект','status':s.statuses.first().pk,'v_qty':'3','v_rate':'12.50','v_client':self.c.pk,'v_flag':'no','v_event_date':'2026-12-22'}
        r=persist_record(self.b,s,data)
        self.assertEqual(r.values['qty'],'3'); self.assertEqual(r.values['client'],self.c.pk)
        self.assertIs(r.values['flag'],False)
        self.assertEqual(formula_value(f,r.values,list(s.fields.all())),Decimal('37.50'))
        self.assertContains(self.client.get(self.url(s)), '37.50')
        response=self.client.post(reverse('custom_schema',args=[s.nav_key]),{'action':'dashboard','metric':'total'})
        self.assertEqual(response.status_code,302)
        self.b.refresh_from_db();self.assertEqual(dashboard_cards(self.b)[0]['value'],Decimal('37.50'))
        self.assertContains(self.client.get('/'), '37,50')
        with self.assertRaises(ValueError): create_field(self.b,s,name='Опасная',code='bad',kind='formula',expression='__import__("os")')
        with self.assertRaises(ValueError): persist_record(self.b,s,dict(data,v_qty='xx'))
        self.assertEqual(s.records.count(),1)

    def test_cross_business_relation_and_file_isolation(self):
        s=self.section()
        other=m.Business.objects.create(owner=self.owner,name='Другой',slug='another-constructor',setup_completed=True,lifetime=True)
        other_client=m.Client.objects.create(business=other,name='Чужой')
        foreign=create_section(other,'Чужие данные')
        create_field(self.b,s,name='Клиент',code='client',kind='client')
        create_field(self.b,s,name='Файл',code='file',kind='file',required=True)
        with self.assertRaises(ValueError): create_field(self.b,s,name='Связь',code='relation',kind='relation',relation=foreign.pk)
        with self.assertRaises(ValueError):
            persist_record(self.b,s,{'title':'Запись','v_client':other_client.pk},{'v_file':SimpleUploadedFile('secret.txt',b'private')})
        r=persist_record(self.b,s,{'title':'Своя','v_client':self.c.pk},{'v_file':SimpleUploadedFile('secret.txt',b'private')})
        f=r.attachments.get()
        res=self.client.get(reverse('custom_attachment',args=[f.pk]))
        self.assertEqual(res.status_code,200); self.assertEqual(b''.join(res.streaming_content),b'private')
        user=get_user_model().objects.create_user(username='foreign-owner')
        m.Business.objects.create(owner=user,name='Чужой',slug='unrelated',setup_completed=True,lifetime=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('custom_attachment',args=[f.pk])).status_code,404)
        self.assertEqual(self.client.get(self.url(s)).status_code,404)

    def test_link_to_owned_section(self):
        s=self.section(); t=self.section('Проекты')
        record=persist_record(self.b,t,{'title':'Стройка'})
        create_field(self.b,s,name='Проект',code='project',kind='relation',relation=t.pk)
        item=persist_record(self.b,s,{'title':'Смета','v_project':record.pk})
        self.assertEqual(item.values['project'],record.pk)
        self.assertContains(self.client.get(self.url(s)),'Стройка')

    def test_automations_status_change_and_board(self):
        s=self.section(); status=s.statuses.last()
        response=self.client.post(reverse('custom_schema',args=[s.nav_key]),{'action':'rule_add','name':'Контроль','event':'status','status':status.pk,'task_title':'Позвонить','due_days':1})
        self.assertEqual(response.status_code,302)
        r=persist_record(self.b,s,{'title':'Объект','status':s.statuses.first().pk})
        self.assertEqual(self.client.get(self.url(s)+'?view=board').status_code,200)
        for _ in range(2):
            self.assertEqual(self.client.post(self.url(s),{'action':'status','pk':r.pk,'status':status.pk}).status_code,302)
        self.assertEqual(s.records.get().tasks.count(),1)
        self.assertContains(self.client.get('/tasks/'),'Позвонить')
        task=r.tasks.get()
        self.assertEqual(self.client.post('/tasks/',{'action':'done','pk':task.pk}).status_code,302)
        task.refresh_from_db();self.assertTrue(task.done)

    def test_csv_atomic_and_safe_export(self):
        s=self.section()
        create_field(self.b,s,name='Цена',code='price',kind='money',required=True)
        url=self.url(s)
        bad=b'title;price\nFirst;12\nSecond;bad\n'
        self.assertEqual(self.client.post(url,{'action':'import','csv':SimpleUploadedFile('bad.csv',bad)}).status_code,200)
        self.assertFalse(s.records.exists())
        valid=b'title;price\n=1+1;12\nSecond;25\n'
        self.assertEqual(self.client.post(url,{'action':'import','csv':SimpleUploadedFile('ok.csv',valid)}).status_code,302)
        self.assertEqual(s.records.count(),2)
        content=self.client.get(url+'?export=csv').content.decode('utf-8-sig')
        self.assertIn("'=1+1",content);self.assertIn('Second',content)

    def test_archive_restores_values(self):
        s=self.section()
        f=create_field(self.b,s,name='Сумма',code='sum',kind='money')
        r=persist_record(self.b,s,{'title':'Запись','v_sum':'20'})
        path=reverse('custom_schema',args=[s.nav_key])
        self.assertEqual(self.client.post(path,{'action':'field_archive','pk':f.pk}).status_code,302)
        persist_record(self.b,s,{'title':'Запись 2'},record_id=r.pk)
        r.refresh_from_db();self.assertEqual(r.values['sum'],'20')
        self.assertEqual(self.client.post(self.url(s),{'action':'archive','pk':r.pk}).status_code,302)
        self.assertEqual(self.client.get(reverse('custom_record',args=[s.nav_key,r.pk])).status_code,404)
        self.assertEqual(self.client.post(self.url(s),{'action':'restore','pk':r.pk}).status_code,302)
        r.refresh_from_db();self.assertFalse(r.archived)

    def test_presets_idempotent_and_additive(self):
        old=self.section('Свой раздел')
        r=persist_record(self.b,old,{'title':'Моя запись'})
        out=apply_preset(self.b,'manufacturing')
        self.assertEqual(len(out),4)
        self.assertEqual(apply_preset(self.b,'manufacturing'),[])
        self.assertTrue(m.CustomRecord.objects.filter(pk=r.pk).exists())
        self.b.refresh_from_db()
        self.assertTrue(self.b.module_preferences['stockdocs'])
        self.assertEqual(self.client.get('/constructor/').status_code,200)
        self.assertEqual(len(PRESETS),15)

    def test_ai_confirm_template_and_read(self):
        session={}
        msg=ask(self.b,'Подключи конфигурацию Фитнес-клубы',[],session)
        self.assertIn('Подтвердите',msg)
        self.assertFalse(self.b.custom_sections.exists())
        result=ask(self.b,'подтверждаю',[],session)
        self.assertIn('Готово',result)
        self.assertTrue(self.b.custom_sections.exists())
        r=run(self.b,'constructor_sections',{})
        self.assertGreater(r['count'],0)
        s=self.b.custom_sections.first()
        row=run(self.b,'constructor_record_create',{'section_id':s.pk,'title':'AI запись','values':{}})
        self.assertIsNotNone(row['id'])
        self.assertEqual(run(self.b,'constructor_records',{'section_id':s.pk})['count'],1)

    def test_stock_purchase_payment_sale_and_production(self):
        material=m.StockProduct.objects.create(business=self.b,name='Доска',quantity=10,cost=20,retail_price=80)
        result=m.StockProduct.objects.create(business=self.b,name='Стол',quantity=0,cost=0,retail_price=100)
        supplier=m.Supplier.objects.create(business=self.b,name='Поставщик')
        doc=m.StockDocument.objects.create(business=self.b,kind='purchase',title='Поставка',supplier=supplier)
        m.StockDocumentLine.objects.create(document=doc,product=material,direction='in',quantity=10,unit_cost=30)
        doc=post_document(self.b,doc.pk)
        material.refresh_from_db();self.assertEqual(material.quantity,20);self.assertEqual(material.cost,25)
        token=uuid4()
        for _ in range(2):
            self.assertEqual(self.client.post('/stock-documents/',{'action':'pay','pk':doc.pk,'amount':'200','method':'cash','token':token}).status_code,302)
        self.assertEqual(doc.payments.count(),1)
        prod=m.StockDocument.objects.create(business=self.b,kind='production',title='Выпуск')
        m.StockDocumentLine.objects.create(document=prod,product=material,direction='out',quantity=4)
        m.StockDocumentLine.objects.create(document=prod,product=result,direction='in',quantity=2)
        post_document(self.b,prod.pk)
        material.refresh_from_db();result.refresh_from_db()
        self.assertEqual(material.quantity,16);self.assertEqual(result.quantity,2);self.assertEqual(result.cost,50)
        create_receipt(self.b,[(result.pk,1,Decimal(100))],self.c,Decimal(100),'cash',str(uuid4()))
        ctx=analytics_context(self.b,{'period':'today'})
        self.assertEqual(ctx['supplier_debt'],100);self.assertEqual(ctx['purchase_paid'],200)
        self.assertEqual(ctx['spent'],50);self.assertEqual(ctx['profit'],50);self.assertEqual(ctx['cash_balance'],-100)
        self.assertEqual(self.client.get('/stock-documents/').status_code,200)

    def test_production_insufficient_stock_rolls_back(self):
        a=m.StockProduct.objects.create(business=self.b,name='A',quantity=4,cost=10)
        c=m.StockProduct.objects.create(business=self.b,name='C',quantity=0,cost=3)
        out=m.StockProduct.objects.create(business=self.b,name='Готовое')
        doc=m.StockDocument.objects.create(business=self.b,kind='production',title='План')
        m.StockDocumentLine.objects.create(document=doc,product=a,direction='out',quantity=2)
        m.StockDocumentLine.objects.create(document=doc,product=c,direction='out',quantity=1)
        m.StockDocumentLine.objects.create(document=doc,product=out,direction='in',quantity=1)
        with self.assertRaises(ValueError): post_document(self.b,doc.pk)
        a.refresh_from_db();out.refresh_from_db();doc.refresh_from_db()
        self.assertEqual(a.quantity,4);self.assertEqual(out.quantity,0)
        self.assertEqual(doc.status,'draft');self.assertEqual(m.StockMovement.objects.count(),0)

    def test_view_pages(self):
        s=self.section()
        for url in ('/constructor/',reverse('custom_schema',args=[s.nav_key]),self.url(s),reverse('custom_record_new',args=[s.nav_key]),'/stock-documents/','/modules/','/analytics/','/'):
            with self.subTest(url=url): self.assertEqual(self.client.get(url).status_code,200)

    def test_every_preset_installs_and_preserves_bottom(self):
        previous=selected_keys(self.b)
        for key in PRESETS:
            with self.subTest(preset=key):
                fresh=m.Business.objects.create(owner=self.owner,name=key,slug='test-'+key,business_type='universal',lifetime=True,setup_completed=True,module_preferences=self.b.module_preferences.copy())
                apply_preset(fresh,key)
                fresh.refresh_from_db()
                self.assertEqual(selected_keys(fresh),previous)
                self.assertEqual(fresh.custom_sections.count(),len(PRESETS[key]['sections']))
                self.assertEqual(apply_preset(fresh,key),[])
                self.assertTrue(all(fresh.module_preferences[k] for k in PRESETS[key]['modules']))

    def test_ai_disabled_custom_section_requires_activation(self):
        from .ai_requirements import ModuleRequired
        s=self.section()
        self.b.refresh_from_db()
        change(self.b,{'changes':{s.nav_key:False}})
        self.b.refresh_from_db()
        with self.assertRaises(ModuleRequired):
            run(self.b,'constructor_records',{'section_id':s.pk})

    def test_ai_stock_document_is_atomic_and_confirmed(self):
        product=m.StockProduct.objects.create(business=self.b,name='Материал',quantity=0,cost=0)
        supplier=run(self.b,'supplier_create',{'name':'Поставщик AI'})
        draft=run(self.b,'stockdoc_create',{'kind':'purchase','title':'AI закупка','supplier_id':supplier['id'],'lines':[{'product_id':product.pk,'direction':'in','quantity':5,'unit_cost':'40.00'}]})
        self.assertEqual(product.quantity,0)
        session={}
        self.assertIn('Подтвердите',ask(self.b,'Проведи складской документ №'+str(draft['id']),[],session))
        product.refresh_from_db();self.assertEqual(product.quantity,0)
        self.assertIn('Готово',ask(self.b,'подтверждаю',[],session))
        product.refresh_from_db();self.assertEqual(product.quantity,5)
        self.assertIn('Нет актуальной',ask(self.b,'подтверждаю',[],session))
        self.assertEqual(run(self.b,'stockdoc_pay',{'id':draft['id'],'amount':'100','method':'cash'})['debt'],'100.00')
        with self.assertRaises(ValueError): run(self.b,'stockdoc_pay',{'id':draft['id'],'amount':'101','method':'cash'})
        with self.assertRaises(ValueError): run(self.b,'stockdoc_post',{'id':draft['id']})
        self.assertEqual(run(self.b,'stockdoc_list',{'kind':'purchase'})['count'],1)
        self.assertIn('Поставщик AI',ask(self.b,'Покажи поставщиков',[],{}))
        from .ai_agent import validate_plan
        with self.assertRaises(ValueError):
            validate_plan([{'action':'stockdoc_post','args':{'id':draft['id']}},{'action':'stock_move','args':{'id':product.pk,'delta':5}}])
