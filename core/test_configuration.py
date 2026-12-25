from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
from .models import Business, Booking
from .questionnaire import questions, apply_answers
from .navigation import available
from .bookings import BookingForm

class ConfigurationTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='test-owner')
        self.business=Business.objects.create(owner=self.user,name='Test',slug='test',business_type='universal',setup_completed=True)
        self.client.force_login(self.user)
        session=self.client.session;session['active_business_id']=self.business.pk;session.save()

    def test_independent_booking(self):
        answers={key:False for key,_,_ in questions()};answers['bookings']=True
        apply_answers(self.business,answers)
        self.assertEqual({k for k,_,_ in available(self.business)}, {'bookings'})
        form=BookingForm({'new_client_name':'Test client','manual_service':'Test work','manual_duration':60,'manual_price':'500','start':(timezone.localtime()+timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'),'status':'planned'},business=self.business)
        self.assertTrue(form.is_valid(),form.errors)
        response=self.client.post(reverse('booking_new'),form.data)
        self.assertEqual(response.status_code,302)
        booking=Booking.objects.get(business=self.business)
        self.assertIsNone(booking.service_id);self.assertIsNone(booking.staff_id);self.assertIsNone(booking.client_id)
        self.assertEqual(booking.display_service,'Test work')

    def test_settings_routes(self):
        for name in ('module_settings','appearance_settings'):
            self.assertEqual(self.client.get(reverse(name)).status_code,200)
