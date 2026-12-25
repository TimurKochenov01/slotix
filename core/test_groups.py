from datetime import timedelta
from django.test import TestCase
from django.contrib.auth.models import User
from django.utils import timezone
from .models import Business, Staff, Client, ClientPass, GroupSession, GroupParticipant

class GroupTests(TestCase):
    def test_capacity_and_pass(self):
        u=User.objects.create_user('groupowner',password='test')
        b=Business.objects.create(owner=u,name='Test',slug='test-group',setup_completed=True,lifetime=True,module_preferences={'groups':True,'staff':True,'passes':True})
        t=Staff.objects.create(business=b,name='Trainer')
        c=Client.objects.create(business=b,name='Client')
        c2=Client.objects.create(business=b,name='Other')
        sub=ClientPass.objects.create(business=b,client=c,name='Pass',remaining=2,price=100)
        s=GroupSession.objects.create(business=b,trainer=t,name='Class',start=timezone.now()-timedelta(hours=2),end=timezone.now()-timedelta(hours=1),capacity=1,price=100)
        self.client.force_login(u)
        self.assertEqual(self.client.get('/groups/').status_code,200)
        self.client.post('/groups/',{'action':'join','session':s.pk,'client':c.pk,'subscription':sub.pk})
        self.client.post('/groups/',{'action':'join','session':s.pk,'client':c2.pk})
        self.assertEqual(s.participants.count(),1)
        p=s.participants.get()
        for _ in range(2): self.client.post('/groups/',{'action':'attend','session':s.pk,'participant':p.pk})
        sub.refresh_from_db(); self.assertEqual(sub.remaining,1)
        self.client.post('/groups/',{'action':'undo','session':s.pk,'participant':p.pk})
        sub.refresh_from_db(); self.assertEqual(sub.remaining,2)
        self.client.post('/groups/',{'action':'attend','session':s.pk,'participant':p.pk})
        sub.refresh_from_db(); self.assertEqual(sub.remaining,1)
        self.client.post('/groups/',{'action':'finish','session':s.pk})
        s.refresh_from_db(); self.assertEqual(s.status,'done')
        self.assertEqual(self.client.get('/analytics/?source=groups').status_code,200)
