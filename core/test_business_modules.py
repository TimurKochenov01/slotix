from datetime import datetime, timedelta, time
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from . import models as m
from .analytics import analytics_context
from .availability import free_slots
from .client_balances import balances
from .group_payments import paid, history
from .ai_groups import conflicts
from .resource_schedule import staff_busy, room_busy
from .visits_rental import rental_amount, tariff_snapshot
from .retail import create_receipt, change_receipt
from .payroll_calc import work_summary

D=Decimal

class ExpandedBusinessTests(TestCase):
    def setUp(self):
        self.owner=get_user_model().objects.create_user(username='expanded-owner')
        self.b=m.Business.objects.create(owner=self.owner,name='CRM',slug='expanded',business_type='universal',setup_completed=True,lifetime=True,
            module_preferences={**{k:True for k in ('clients','bookings','services','finance','groups','passes','staff','rooms','hourly','visits','inventory','sales','orders','vehicles','loyalty','payroll','workorders')},
                                '_features':{'passes.attendance':True,'passes.expiry':True,'passes.freeze':True,'hourly.weekend':True,'hourly.extend':True,'visits.travel':True,'sales.returns':True}})
        self.c=m.Client.objects.create(business=self.b,name='Клиент')
        self.staff=m.Staff.objects.create(business=self.b,name='Тренер')
        self.room=m.Room.objects.create(business=self.b,name='Зал',capacity=8)
        self.product=m.StockProduct.objects.create(business=self.b,name='Материал',quantity=10,cost=20,retail_price=100)
        self.client.force_login(self.owner)
        self.today=timezone.localdate()
        self.start=timezone.make_aware(datetime.combine(self.today+timedelta(days=1),time(11)))
        self.end=self.start+timedelta(hours=1)

    def post(self,path,**data):
        return self.client.post(path,data)

    def test_pass_payment_and_manual_attendance(self):
        url='/section/passes/'
        token=uuid4()
        args=dict(action='add',name='Абонемент',remaining=3,price=1000,paid=200,method='cash',client=self.c.pk,token=token)
        self.assertEqual(self.post(url,**args).status_code,302)
        self.assertEqual(self.post(url,**args).status_code,302)
        sub=m.ClientPass.objects.get()
        paytoken=uuid4()
        for _ in range(2): self.assertEqual(self.post(url,action='pay',pk=sub.pk,amount=300,method='card',token=paytoken).status_code,302)
        self.assertEqual(sub.payments.count(),2)
        self.assertEqual(self.post(url,action='pay',pk=sub.pk,amount=501,method='cash',token=uuid4()).status_code,200)
        ctx=analytics_context(self.b,{'source':'passes','period':'today'})
        self.assertEqual(ctx['revenue'],500)
        self.assertEqual(ctx['debt'],500)
        self.assertEqual(balances(self.b,self.c)['account_debt'],500)
        token=uuid4()
        for _ in range(2): self.assertEqual(self.post(url,action='use',pk=sub.pk,token=token).status_code,302)
        sub.refresh_from_db(); self.assertEqual(sub.remaining,2)
        self.assertEqual(self.post(url,action='undo',pk=sub.pk,attendance_id=sub.attendance.get().pk).status_code,302)
        sub.refresh_from_db(); self.assertEqual(sub.remaining,3)
        self.assertEqual(self.client.get(url).status_code,200)

    def test_group_advance_refund_keeps_history_and_blocks_duplicates(self):
        s=m.GroupSession.objects.create(business=self.b,trainer=self.staff,room=self.room,name='Йога',start=self.start,end=self.end,capacity=2,price=500)
        p=m.GroupParticipant.objects.create(session=s,client=self.c,price=500)
        args=dict(session=s.pk,participant=p.pk,amount=200,method='card',token=uuid4())
        self.assertEqual(self.post('/groups/',action='pay',**args).status_code,302)
        self.assertEqual(self.post('/groups/',action='pay',**args).status_code,200)
        args.update(amount=200,token=uuid4())
        self.assertEqual(self.post('/groups/',action='refund',**args).status_code,302)
        self.assertEqual(paid(p),0)
        self.assertEqual([D(x['amount']) for x in history(p)],[200,-200])
        self.assertEqual(self.post('/groups/',action='remove',session=s.pk,participant=p.pk).status_code,200)
        self.assertTrue(m.GroupParticipant.objects.filter(pk=p.pk).exists())
        self.assertEqual(self.post('/groups/',action='cancel',session=s.pk).status_code,302)
        ctx=analytics_context(self.b,{'period':'today','source':'groups'})
        self.assertEqual(ctx['revenue'],0)
        self.assertEqual(self.client.get('/groups/').status_code,200)

    def test_staff_conflicts_visit_group_booking(self):
        visit=m.FieldVisit.objects.create(business=self.b,client=self.c,staff=self.staff,name='Выезд',address='Адрес',start=self.start,end=self.end,price=500)
        self.assertTrue(staff_busy(self.b,self.staff,self.start,self.end))
        self.assertNotIn('11:00',free_slots(self.staff,self.start.date(),60))
        session=m.GroupSession(business=self.b,trainer=self.staff,name='Группа',start=self.start,end=self.end,capacity=2,price=100)
        with self.assertRaises(ValueError): conflicts(self.b,session)
        visit.status='cancelled'; visit.save()
        conflicts(self.b,session)
        session.save()
        self.assertTrue(staff_busy(self.b,self.staff,self.start,self.end))
        response=self.post('/visits/',action='add',name='Второй выезд',address='Адрес',start=self.start.strftime('%Y-%m-%dT%H:%M'),end=self.end.strftime('%Y-%m-%dT%H:%M'),price=500,travel=0,cost=0,client=self.c.pk,staff=self.staff.pk)
        self.assertEqual(response.status_code,200)
        self.assertEqual(m.FieldVisit.objects.count(),1)

    def test_visit_materials_and_payroll_and_finance(self):
        now=timezone.now()
        v=m.FieldVisit.objects.create(business=self.b,client=self.c,staff=self.staff,name='Выезд',address='Адрес',start=now-timedelta(hours=2),end=now-timedelta(hours=1),price=500,travel=100,cost=30)
        self.assertEqual(self.post('/visits/',action='material',pk=v.pk,product=self.product.pk,quantity=3).status_code,302)
        self.product.refresh_from_db(); self.assertEqual(self.product.quantity,10)
        self.assertEqual(self.post('/visits/',action='done',pk=v.pk).status_code,302)
        self.product.refresh_from_db(); self.assertEqual(self.product.quantity,7)
        self.assertEqual(self.post('/visits/',action='done',pk=v.pk).status_code,200)
        self.assertEqual(m.StockMovement.objects.count(),1)
        token=uuid4()
        for _ in range(2): self.assertEqual(self.post('/visits/',action='pay',pk=v.pk,amount=250,token=token,method='transfer').status_code,302)
        self.assertEqual(v.payments.get().method,'transfer')
        ctx=analytics_context(self.b,{'period':'today','source':'visits'})
        self.assertEqual(ctx['spent'],90); self.assertEqual(ctx['revenue'],250); self.assertEqual(ctx['debt'],350)
        self.assertIn(('Выезды',1,D(500)),work_summary(self.b,self.staff,self.today))
        self.assertEqual(self.client.get('/visits/').status_code,200)

    def test_reservation_and_hour_bands(self):
        weekday=self.start.weekday()
        m.RentalTariff.objects.create(room=self.room,weekday=weekday,rate=100)
        m.RentalTimeTariff.objects.create(room=self.room,weekday=weekday,start_time=time(11),end_time=time(12),rate=200)
        obj=m.RentalSession(started=self.start-timedelta(minutes=30),rate=50,tariff_snapshot=tariff_snapshot(self.room))
        self.assertEqual(rental_amount(obj,self.end+timedelta(minutes=30)),300)
        args=dict(action='reserve',room=self.room.pk,client=self.c.pk,start=self.start.strftime('%Y-%m-%dT%H:%M'),end=self.end.strftime('%Y-%m-%dT%H:%M'),rate=50)
        self.assertEqual(self.post('/rentals/',**args).status_code,302)
        self.assertEqual(self.post('/rentals/',**args).status_code,200)
        hold=m.RentalReservation.objects.get()
        self.assertTrue(room_busy(self.b,self.room,self.start,self.end))
        with patch('core.visits_rental.timezone.now',return_value=self.start+timedelta(minutes=1)):
            self.assertEqual(self.post('/rentals/',action='reservation_start',pk=hold.pk).status_code,302)
        hold.refresh_from_db()
        self.assertEqual(hold.status,'started')
        self.assertEqual(hold.session.tariff_snapshot['_bands'][0]['rate'],'200.00')
        self.assertEqual(self.client.get('/rentals/').status_code,200)

    def test_repair_payment_stock_and_payroll(self):
        vehicle=m.Vehicle.objects.create(business=self.b,client=self.c,name='Автомобиль')
        order=m.RepairOrder.objects.create(business=self.b,vehicle=vehicle,staff=self.staff,title='Ремонт',labor=500)
        url='/repair-orders/'
        self.assertEqual(self.post(url,action='part',pk=order.pk,product=self.product.pk,quantity=2,price=100).status_code,302)
        self.assertEqual(self.post(url,action='start',pk=order.pk).status_code,302)
        self.assertEqual(self.post(url,action='finish',pk=order.pk).status_code,302)
        self.product.refresh_from_db(); self.assertEqual(self.product.quantity,8)
        self.assertEqual(self.post(url,action='pay',pk=order.pk,amount=400,method='card',token=uuid4()).status_code,302)
        self.assertEqual(order.payments.get().method,'card')
        ctx=analytics_context(self.b,{'period':'today','source':'repair'})
        self.assertEqual(ctx['revenue'],400); self.assertEqual(ctx['debt'],300); self.assertEqual(ctx['spent'],40)
        self.assertEqual(self.client.get(url).status_code,200)

    def test_loyalty_snapshot_and_return(self):
        self.b.loyalty_bonus_rate=5; self.b.save()
        key=str(uuid4())
        create_receipt(self.b,[(self.product.pk,1,D(100))],self.c,D(0),'cash',key)
        r=m.RetailReceipt.objects.get(); self.assertEqual(r.bonus_rate,5)
        self.b.loyalty_bonus_rate=20; self.b.save()
        change_receipt(self.b,r.pk,'pay',D(100),'cash',str(uuid4()))
        self.assertEqual(m.LoyaltyAccount.objects.get(client=self.c).balance,5)
        change_receipt(self.b,r.pk,'return',D(0),'cash',str(uuid4()))
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity,10)
        self.assertEqual(m.LoyaltyAccount.objects.get(client=self.c).balance,0)
        self.assertEqual(analytics_context(self.b,{'source':'sales','period':'today'})['revenue'],0)

    def test_tenant_isolation(self):
        other=m.Business.objects.create(owner=self.owner,name='Other',slug='expanded-other')
        person=m.Client.objects.create(business=other,name='Other')
        response=self.post('/section/passes/',action='add',name='Foreign',remaining=2,price=100,paid=0,method='cash',token=uuid4(),client=person.pk)
        self.assertEqual(response.status_code,200)
        self.assertFalse(m.ClientPass.objects.exists())

    def test_module_pages_render(self):
        for url in ('/groups/','/section/passes/','/rentals/','/visits/','/repair-orders/','/loyalty/','/stock/','/section/sales/','/payroll/','/analytics/',f'/clients/{self.c.pk}/'):
            with self.subTest(url=url): self.assertEqual(self.client.get(url).status_code,200)

    def test_group_pass_value_payroll_and_duplicate_payment(self):
        self.b.module_preferences['_features']['payroll.percent']=True
        self.b.save()
        sub=m.ClientPass.objects.create(business=self.b,client=self.c,name='Пакет',remaining=2,price=1200,visit_value=400)
        now=timezone.now()
        s=m.GroupSession.objects.create(business=self.b,trainer=self.staff,name='Йога',start=now-timedelta(hours=2),end=now-timedelta(hours=1),capacity=3,price=500)
        p=m.GroupParticipant.objects.create(session=s,client=self.c,subscription=sub,price=0)
        self.assertEqual(self.post('/groups/',action='attend',session=s.pk,participant=p.pk).status_code,302)
        self.assertEqual(self.post('/groups/',action='finish',session=s.pk).status_code,302)
        self.assertIn(('Групповые занятия',1,D(400)),work_summary(self.b,self.staff,self.today))
        self.assertEqual(self.post('/payroll/',action='accrue',staff=self.staff.pk,month=self.today,kind='percent',value=50).status_code,302)
        a=m.PayrollAccrual.objects.get()
        self.assertEqual(a.amount,200)
        token=uuid4()
        for _ in range(2): self.assertEqual(self.post('/payroll/',action='pay',pk=a.pk,amount=100,token=token).status_code,302)
        a.refresh_from_db()
        self.assertEqual(a.paid,100)
        self.assertEqual(m.Expense.objects.count(),1)
        ctx=analytics_context(self.b,{'period':'today','source':'payroll'})
        self.assertEqual(ctx['payroll_spent'],100); self.assertEqual(ctx['payroll_debt'],100)

    def test_insufficient_material_rolls_back_everything(self):
        now=timezone.now()
        v=m.FieldVisit.objects.create(business=self.b,name='Выезд',address='Адрес',start=now-timedelta(hours=2),end=now-timedelta(hours=1),price=500)
        other=m.StockProduct.objects.create(business=self.b,name='Другой',quantity=0,cost=10)
        m.VisitMaterial.objects.create(visit=v,product=self.product,quantity=1)
        m.VisitMaterial.objects.create(visit=v,product=other,quantity=2)
        self.assertEqual(self.post('/visits/',action='done',pk=v.pk).status_code,200)
        v.refresh_from_db(); self.product.refresh_from_db()
        self.assertEqual(v.status,'planned'); self.assertEqual(self.product.quantity,10)
        self.assertEqual(m.StockMovement.objects.count(),0)

    def test_old_debt_and_payment_day(self):
        old=self.today-timedelta(days=5)
        sub=m.ClientPass.objects.create(business=self.b,client=self.c,name='Старый',remaining=2,price=500,day=old)
        m.PassPayment.objects.create(subscription=sub,amount=100,day=old,token='old')
        m.PassPayment.objects.create(subscription=sub,amount=150,day=self.today,token='new')
        ctx=analytics_context(self.b,{'period':'today','source':'passes'})
        self.assertEqual(ctx['revenue'],150); self.assertEqual(ctx['debt'],250)
        self.assertEqual(ctx['completed_value'],0)

    def test_disabled_pass_changes_are_blocked(self):
        self.b.module_preferences['passes']=False; self.b.save()
        response=self.post('/section/passes/',action='add',name='No',remaining=2,price=50,paid=0,method='cash',token=uuid4(),client=self.c.pk)
        self.assertEqual(response.status_code,302)
        self.assertFalse(m.ClientPass.objects.exists())
