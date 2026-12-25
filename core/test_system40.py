from datetime import timedelta
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.urls import reverse
from .models import Business, Booking
from .business_presets import install_table, TABLES
from .system40 import rows, apply, VIEWS
from .booking_payments import accept,paid
from .ai_agent import ask

class WorkspaceTests(TestCase):
    def setUp(self):
        user=get_user_model().objects.create_user(username='core40')
        self.client.force_login(user)
        self.b=Business.objects.create(owner=user,name='Тест',business_type='universal',
            slug='test40',setup_completed=True,lifetime=True,module_preferences={
                'bookings':True,'inventory':True,'clients':True,'_features':{'bookings.deposit':True}})

    def test_sections(self):
        self.assertEqual(set(VIEWS),set(TABLES))
        for key in TABLES:
            with self.subTest(key=key):
                s=install_table(self.b,key)
                r=s.records.create(title='Пример',status=s.statuses.first())
                url=reverse('custom_section',args=[s.nav_key])
                response=self.client.get(url)
                self.assertContains(response,'data-kind="'+key+'"')
                self.assertContains(response,'Пример')
                self.assertContains(self.client.get(url,{'view':'table'}),'Пример')
                self.assertContains(self.client.get(reverse('layout40'),{'section':s.nav_key}),s.name)
                self.assertTrue(r.status.stage_key)

    def test_labels(self):
        b=self.b
        s=install_table(b,'leads')
        b.refresh_from_db()
        r=s.records.create(title='Договор',values={'budget':'543'})
        values={f['code']:dict(label=f['name'],pos=i,required=False,visible=True) for i,f in enumerate(rows(b,s.nav_key))}
        values['budget'].update(label='Чек',visible=False)
        apply(b,s.nav_key,'Сделки',values)
        r.refresh_from_db()
        self.assertEqual(r.values['budget'],'543')
        self.assertFalse(s.fields.get(code='budget').visible)
        self.assertNotContains(self.client.get(reverse('custom_section',args=[s.nav_key])),'>543<')

    def test_rename(self):
        session={}
        for message in ['Переименуй раздел Склад в Бар','Подтверждаю']:
            result=ask(self.b,message,[],session)
            self.b.refresh_from_db()
        self.assertEqual(self.b.module_preferences.get('_layouts',{}).get('inventory',{}).get('label'),'Бар',result)
        self.assertContains(self.client.get('/modules/fields/?section=inventory'),'Бар')

    def test_advance(self):
        t=timezone.now()
        r=Booking.objects.create(business=self.b,start=t,end=t+timedelta(hours=1),duration=60,price=500)
        accept(self.b,r.pk,200,'cash','first')
        accept(self.b,r.pk,200,'cash','first')
        self.assertEqual(paid(r),200)
        with self.assertRaises(ValueError):accept(self.b,r.pk,301,'cash')
        r.status='done'
        r.save()
        accept(self.b,r.pk,300,'card')
        self.assertEqual(paid(r),500)
        b=self.b
        b.module_preferences['finance']=True
        b.module_preferences['_features'].update({'finance.payment_types':True,'finance.debts':True})
        b.save()
        b.clients.create(name='Игорь')
        response=self.client.get('/analytics/')
        self.assertEqual(sum(response.context['methods40'].values()),500)

    def test_transfer(self):
        from .bridges import preview,execute
        b=self.b
        b.module_preferences['workorders']=True
        b.save()
        s=install_table(b,'leads')
        b.refresh_from_db()
        s.fields.filter(code='budget').update(name='Стоимость договора')
        r=s.records.create(title='Сделка',values={'budget':'543'})
        offer=preview(b,r)
        self.assertIn('token',offer)
        execute(b,s.nav_key,r.pk,offer['token'])
        self.assertIn('done',preview(b,r))

    def test_ai_client(self):
        from .ai_tools import execute
        b=self.b
        b.module_preferences['_features']['clients.fields']=True
        b.save()
        result=execute(b,'record_create',dict(entity='clients',values={'name':'Анна','email':'user@example.org'}))
        self.assertEqual(result['email'],'user@example.org')
