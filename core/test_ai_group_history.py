from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from .models import Business, Client, GroupSession, GroupParticipant, Staff
from .group_payments import pay, history
from .ai_group_history import payment_history, request
from .ai_agent import ask, perform, run
from .ai_display import cards


class GroupPaymentHistoryTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username='history-owner')
        self.business = Business.objects.create(owner=self.owner,name='Test',slug='group-history',
            business_type='universal',setup_completed=True,lifetime=True,
            module_preferences={'groups':True,'staff':True,'clients':True})
        self.client_record = Client.objects.create(business=self.business,name='Тестовый клиент')
        staff = Staff.objects.create(business=self.business,name='Тест-Мастер')
        start = timezone.make_aware(datetime(2026,12,12,10))
        self.group = GroupSession.objects.create(business=self.business,trainer=staff,name='Тест-Йога',
            start=start,end=start+timedelta(hours=1),capacity=5,price=Decimal('500'))
        self.participant = GroupParticipant.objects.create(session=self.group,client=self.client_record,price=Decimal('500'))
        with patch('core.group_payments.timezone.localdate', return_value=date(2026,12,11)):
            pay(self.participant, Decimal('200'), 'cash', token='group-first')
        with patch('core.group_payments.timezone.localdate', return_value=date(2026,12,19)):
            pay(self.participant, Decimal('300'), 'card', token='group-second')

    def test_separate_payment_rows_and_dates(self):
        data = run(self.business,'group_payment_history',{'id':self.group.pk,'client_id':self.client_record.pk})
        self.assertEqual(data['count'],2)
        self.assertEqual(Decimal(data['all_paid']),500)
        self.assertEqual(Decimal(data['period_paid']),500)
        self.assertEqual(Decimal(data['debt']),0)
        self.assertEqual([Decimal(r['amount']) for r in data['rows']],[200,300])
        self.assertEqual([r['day'] for r in data['rows']],['2026-12-11','2026-12-19'])
        self.assertEqual([r['method'] for r in data['rows']],['Наличные','Карта'])
        self.assertEqual([r['session_day'] for r in data['rows']],['2026-12-12']*2)

    def test_distinguishes_payment_and_session_dates(self):
        args={'id':self.group.pk,'session_day':'2026-12-12','payment_start':'2026-12-19','payment_end':'2026-12-19'}
        data=payment_history(self.business,args)
        self.assertEqual(data['count'],1)
        self.assertEqual(Decimal(data['period_paid']),300)
        self.assertEqual(Decimal(data['all_paid']),500)
        args.update(payment_start='2026-12-12',payment_end='2026-12-12')
        data=payment_history(self.business,args)
        self.assertEqual(data['count'],0)
        self.assertEqual(Decimal(data['period_paid']),0)

    def test_natural_language_read_without_groq(self):
        session={}
        text='Покажи историю платежей Тестового клиента за групповое занятие Тест-Йога. Мне нужны именно отдельные платежи, а не информация о занятии.'
        answer=ask(self.business,text,[],session)
        result=session[f'ai_display_{self.business.pk}'][0]
        self.assertEqual(result['action'],'group_payment_history',answer)
        self.assertEqual(result['result']['count'],2)
        display=cards([result])
        self.assertEqual([g['title'] for g in display],['Итоги оплат','Отдельные платежи'])
        self.assertEqual([r['title'] for r in display[1]['rows']],['200 ₽','300 ₽'])
        self.assertEqual(len(history(self.participant)),2)
        self.assertNotIn(f'ai_pending_{self.business.pk}',session)

    def test_whole_month_and_group_session_date(self):
        with patch('core.ai_group_history.timezone.localdate',return_value=date(2026,12,19)):
            for text,expected in [
                ('Покажи все платежи за групповые занятия за декабрь',{'payment_start':'2026-12-01','payment_end':'2026-12-31'}),
                ('Покажи историю платежей за групповое занятие «Тест-Йога» 12 декабря 2026 года',{'session_day':'2026-12-12','group_name':'Тест-Йога'}),
            ]:
                args=request(self.business,text)[0]['args']
                self.assertEqual(args,expected)

    def test_scope_other_business(self):
        other=Business.objects.create(owner=self.owner,name='Other',slug='other-history',setup_completed=True)
        with self.assertRaisesRegex(ValueError,'не найдено'):
            payment_history(other,{'id':self.group.pk})
        self.assertEqual(payment_history(other,{})['count'],0)
        with self.assertRaises(ValueError):
            payment_history(self.business,{'start':'2026-12-12'})

    def test_group_total_separate_from_client_total(self):
        c=Client.objects.create(business=self.business,name='Другой клиент')
        p=GroupParticipant.objects.create(session=self.group,client=c,price=Decimal('500'))
        pay(p,100,'transfer',token='other-client-payment')
        data=payment_history(self.business,{'id':self.group.pk,'client_id':self.client_record.pk})
        self.assertEqual(Decimal(data['all_paid']),500)
        self.assertEqual(Decimal(data['session_paid']),600)
        self.assertEqual(data['count'],2)

    def test_confirmation_display_is_final_but_audit_is_historical(self):
        c=Client.objects.create(business=self.business,name='New client')
        p=GroupParticipant.objects.create(session=self.group,client=c,price=Decimal('500'))
        pay(p,200,'cash',token='third-first')
        args={'id':self.group.pk,'participant_id':p.pk}
        session={}
        with patch('core.ai_groups.timezone.now', return_value=timezone.make_aware(datetime(2026,12,19,12))):
            perform(self.business,[{'action':'group_attend','args':args},
                  {'action':'group_pay','args':dict(args,amount='300',method='cash',token='third-final')}],session,'audit')
        display=session[f'ai_display_{self.business.pk}']
        self.assertEqual(Decimal(display[0]['result']['revenue']),1000)
        self.assertEqual(Decimal(session['audit'][0]['results'][0]['result']['revenue']),700)
        self.assertEqual(Decimal(display[1]['result']['paid']),500)
