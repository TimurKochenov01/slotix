from unittest.mock import patch
from django.test import TestCase
from django.contrib.auth import get_user_model
from .models import Business,CustomRule
from .setup_planner import build,PRESETS
from .onboarding import install

class SetupTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='first')
        self.client.force_login(self.user)
        self.url='/'
    def draft(self):
        return self.client.get(self.url).context['draft']
    def send(self,a,**fields):
        return self.client.post(self.url,dict(action=a,revision=self.draft()['revision'],**fields))
    def review(self):
        p=self.draft()['plan']
        return self.send('review',activity=p['activity'],keys=p['keys'],features=p['features'],home=p['home'],nav=p['nav'])
    def test_all_templates(self):
        for k in PRESETS:
            with self.subTest(key=k):
                b=install(self.user,None,dict(plan=build(dict(presets=[k])),name=k,slug=k,color='#ff9988'))
                self.assertEqual(b.custom_sections.count(),len(PRESETS[k]['sections']))
                self.assertFalse(b.online_booking)
    def test_combined(self):
        self.assertContains(self.client.get('/'),'name="preset"',count=15)
        self.send('templates',name='Студия',preset=['beauty','fitness'])
        self.assertEqual(self.review().status_code,302)
        self.assertFalse(Business.objects.exists())
        self.assertContains(self.client.get('/'),'Создать CRM')
        self.send('confirm')
        b=Business.objects.get()
        self.assertTrue(b.module_preferences['groups'])
        self.assertEqual(b.custom_sections.filter(template_key='preset:leads').count(),1)
        self.assertContains(self.client.get('/'),'Студия')
    @patch('core.setup_planner.ask_model')
    def test_chat(self,model):
        custom=[dict(name='Животные',fields=[dict(name='Вес',kind='number',code='weight')]),dict(name='Корма',fields=[dict(name='Животное',kind='relation',code='animal',relation='Животные'),dict(name='Цена',code='rate',kind='money'),dict(name='Объём',code='qty',kind='number'),dict(name='Сумма',kind='formula',code='total',expression='qty * rate')],task='Проверить запас',metric='total')]
        model.return_value=(build(dict(custom=custom,home=['x_0'],nav=['x_1'])),'Добавить склад?')
        self.send('ask',description='Ферма',name='Хутор')
        self.assertContains(self.client.get('/'),'Добавить склад?')
        self.send('ask',description='Нет')
        self.assertEqual(len(model.call_args.args[1]),3)
        self.review()
        self.assertFalse(Business.objects.exists())
        self.send('confirm')
        b=Business.objects.get()
        self.assertEqual(b.custom_sections.count(),2)
        self.assertEqual(b.module_preferences['_navigation'],[b.custom_sections.get(name='Корма').nav_key])
        self.assertEqual(CustomRule.objects.count(),1)
    @patch('core.setup_planner.ask_model',side_effect=RuntimeError)
    def test_no_groq(self,mock):
        self.assertContains(self.send('ask',description='Студия печати',name='Фотон'),'Студия печати')
        self.send('manual')
        self.assertEqual(self.draft()['text'],'Студия печати')
        self.send('review',activity='Печать',keys=['sales'],nav=['sales'])
        self.assertContains(self.client.get('/'),'Склад')
        self.send('confirm')
        self.assertTrue(Business.objects.get().module_preferences['inventory'])
    def test_new_business(self):
        original=Business.objects.create(owner=self.user,slug='orig',name='Первая',setup_completed=True,business_type='universal')
        self.url='/workspaces/new/'
        self.send('manual',name='Вторая')
        self.send('confirm')
        self.assertEqual(Business.objects.count(),1)
        self.review()
        token=self.draft()['revision']
        for i in range(2):self.client.post(self.url,{'action':'confirm','revision':token})
        self.assertEqual(Business.objects.count(),2)
        self.assertNotEqual(self.client.session['active_business_id'],original.pk)
    def test_invalid_fields(self):
        with self.assertRaises(ValueError):
            build(dict(custom=[dict(name='Тест',fields=[dict(name='Сумма',kind='formula',code='total',expression='exec(1)')])]))
    def test_groq_transport_and_fallback(self):
        import json,os
        from urllib.error import HTTPError
        from unittest.mock import MagicMock
        from .setup_planner import ask_model
        fake=MagicMock()
        fake.__enter__.return_value.read.return_value=json.dumps({'choices':[{'message':{'content':json.dumps({'presets':['manufacturing'],'reply':'Нужна доставка?'})}}]}).encode()
        with patch.dict(os.environ,{'GROQ_API_KEY':'test-only'}),patch('core.setup_planner.urlopen',side_effect=[HTTPError('',429,'limit',{},None),fake]) as api:
            p,msg=ask_model(self.user,[{'role':'user','content':'Делаем мебель'}],None)
            self.assertIn('stockdocs',p['keys'])
            self.assertEqual(msg,'Нужна доставка?')
            self.assertEqual(api.call_count,2)
            self.assertNotIn('test-only',api.call_args.args[0].data.decode())
    def test_transaction_rollback(self):
        from django.db import IntegrityError
        with patch('core.onboarding.create_field',side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                install(self.user,None,dict(plan=build(dict(presets=['retail'])),name='Test',slug='test-shop',color='#444444'))
        self.assertFalse(Business.objects.exists())
