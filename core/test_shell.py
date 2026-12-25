from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import resolve
from .models import Business,CustomSection
from .modules import CATALOG,CORE
from .shell import shell,week

class ShellTests(TestCase):
    def setUp(self):
        user=get_user_model().objects.create_user(username='shell')
        self.b=Business.objects.create(owner=user,name='Компания',slug='ui-check',business_type='universal',lifetime=True,setup_completed=True,module_preferences={**dict.fromkeys([*CATALOG,*CORE],True),'_navigation':['clients','services','inventory','finance'],'_home_navigation':['groups','clients','sales']})
        self.client.force_login(user)

    def test_all_destinations(self):
        CustomSection.objects.create(business=self.b,name='Мои договоры')
        ctx=shell(self.b)
        links=[a for title,items in ctx['menu_groups'] for a in items]
        self.assertEqual(len(set(x['key'] for x in links)),len(links))
        for a in links: resolve(a['url'].split('#')[0])
        self.assertEqual([l['key'] for l in ctx['dock']],['home','clients','services','inventory','finance'])
        self.assertEqual([l['key'] for l in ctx['shortcuts']],['groups','sales'])
        self.assertContains(self.client.get('/'),'Мои договоры')

    def test_disabled_sections(self):
        self.b.module_preferences={'inventory':False,'bookings':False,'finance':False}
        self.b.save()
        page=self.client.get('/')
        self.assertNotContains(page,'data-sx="inventory"')
        self.assertNotContains(page,'class="sx-chart"')
        self.assertNotContains(page,'Выручка сегодня')

    def test_settings_and_pages(self):
        for url in ['/','/modules/','/appearance/','/analytics/','/constructor/','/stock/','/ai/','/operations/']:
            with self.subTest(page=url):
                res=self.client.get(url)
                self.assertContains(res,'id="sx-side"',count=1)
                self.assertContains(res,'id="sx-dock"',count=1)
        self.assertEqual(len(week(self.b)),7)
        self.assertContains(self.client.get('/appearance/'),'data-pref="density"')

    def test_anonymous(self):
        self.client.logout()
        self.assertNotContains(self.client.get('/'),'id="sx-side"')
