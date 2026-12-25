from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils.dateparse import parse_datetime
from .models import Business

class ChatTests(TestCase):
    def setUp(self):
        u=get_user_model().objects.create_user(username='chat38')
        self.b=Business.objects.create(owner=u,name='Chat',slug='chat38',business_type='universal',
            lifetime=True,setup_completed=True,module_preferences={'inventory':True})
        self.client.force_login(u)
        self.key=f'ai_chat_{self.b.pk}'

    def post(self,msg):
        return self.client.post('/ai/',dict(space=self.b.pk,message=msg),HTTP_X_SLOTIX_CHAT='1')

    def test_chat(self):
        page=self.post('Добавь на склад: 3 тест — 100')
        self.assertContains(page,'sxai-confirm')
        self.assertContains(page,'<article',count=2)
        self.assertContains(page,'<time ',count=2)
        self.assertNotContains(page,'<html')
        self.assertFalse(self.b.stock_products.exists())
        page=self.post('Подтверждаю')
        self.assertNotContains(page,'sxai-confirm')
        self.assertContains(page,'sxai-result')
        self.assertEqual(self.b.stock_products.get().quantity,3)
        history=self.client.session[self.key]
        self.assertLessEqual(parse_datetime(history[0]['at']),parse_datetime(history[1]['at']))
        self.assertContains(self.client.get('/ai/'),'<time ',count=4)

    def test_old(self):
        s=self.client.session
        s[self.key]=[{'role':'user','text':'Старый текст'}]
        s.save()
        page=self.client.get('/ai/')
        self.assertContains(page,'Старый текст')
        self.assertNotContains(page,'<time ')
        self.assertEqual(self.client.post('/ai/',{'message':'Покажи склад'}).status_code,302)

    def test_space(self):
        res=self.client.post('/ai/',dict(space=0,message='Покажи склад'),HTTP_X_SLOTIX_CHAT='1')
        self.assertEqual(res.status_code,409)
        self.assertNotIn(self.key,self.client.session)

    def test_escape(self):
        self.assertContains(self.post('Добавь на склад: 2 <script> — 10'),'&lt;script&gt;')
