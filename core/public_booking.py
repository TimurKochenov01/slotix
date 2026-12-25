from datetime import datetime, timedelta
import re

from django import forms
from django.http import JsonResponse
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, render, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.views.decorators.cache import never_cache

from .availability import free_slots
from .booking_actions import customer_token
from .security import rate_limit
from .notifications import enqueue
from .models import Business, Booking, Client, Service, Staff


class PublicBookingForm(forms.Form):
    service = forms.ModelChoiceField(queryset=Service.objects.none(), label='Услуга')
    staff = forms.ModelChoiceField(queryset=Staff.objects.none(), label='Сотрудник')
    day = forms.DateField(label='Дата', widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}))
    slot = forms.ChoiceField(label='Свободное время')
    name = forms.CharField(label='Ваше имя', max_length=120)
    phone = forms.CharField(label='Телефон', max_length=40)
    consent = forms.BooleanField(label='Согласен на обработку имени и телефона для оформления записи')

    def __init__(self, *args, business, selection, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['service'].queryset = business.services.filter(active=True)
        from .modules import feature_enabled
        if feature_enabled(business,'online','deposit'):
            self.fields['service'].label_from_instance=lambda o:o.name+(f' · аванс {o.deposit} ₽' if o.deposit else '')

        service = self.fields['service'].queryset.filter(pk=selection.get('service')).first() if str(selection.get('service', '')).isdigit() else None
        staff_qs = business.staff.filter(active=True, services=service) if service else Staff.objects.none()
        self.fields['staff'].queryset = staff_qs
        staff = staff_qs.filter(pk=selection.get('staff')).first() if str(selection.get('staff', '')).isdigit() else None
        today = timezone.localdate()
        self.fields['day'].widget.attrs.update(min=today.isoformat(), max=(today + timedelta(days=60)).isoformat())
        try:
            day = datetime.strptime(selection.get('day') or today.isoformat(), '%Y-%m-%d').date()
        except (ValueError, TypeError):
            day = None
        slots = free_slots(staff, day, service.duration) if staff and day and today <= day <= today + timedelta(days=60) else []
        self.fields['slot'].choices = [('', 'Выберите время' if slots else 'Нет свободного времени')] + [(s, s) for s in slots]

    def clean_phone(self):
        value = self.cleaned_data['phone']
        digits = re.sub(r'\D', '', value)
        if not 7 <= len(digits) <= 15:
            raise forms.ValidationError('Введите корректный телефон.')
        if len(digits) == 11 and digits.startswith('8'):
            digits = '7' + digits[1:]
        return '+' + digits


@never_cache
@require_http_methods(['GET', 'POST'])
def public_booking(request, slug):
    if request.method == 'POST':
        limited = rate_limit(request, 'public-booking', 12)
        if limited is not None:
            return limited
    business = get_object_or_404(Business, slug=slug, online_booking=True)
    if not business.access_active:
        return render(request, "public_booking.html", {"business": business, "closed": True}, status=403)
    if request.method == 'GET' and request.GET.get('availability') == '1':
        form = PublicBookingForm(business=business, selection=request.GET)
        return JsonResponse({
            'staff': [{'id': s.pk, 'name': s.name} for s in form.fields['staff'].queryset],
            'slots': [value for value, label in form.fields['slot'].choices if value],
        })
    selection = request.POST if request.method == 'POST' else request.GET
    if request.method == 'POST':
        with transaction.atomic():
            # Та же блокировка, что используется в кабинете владельца.
            Business.objects.filter(pk=business.pk).update(name=F('name'))
            business.refresh_from_db()
            if not business.online_booking or not business.access_active:
                return render(request, 'public_booking.html', {'business': business, 'closed': True}, status=403)
            form = PublicBookingForm(request.POST, business=business, selection=selection)
            if form.is_valid():
                data = form.cleaned_data
                service, staff = data['service'], data['staff']
                start = timezone.make_aware(datetime.combine(data['day'], datetime.strptime(data['slot'], '%H:%M').time()))
                end = start + timedelta(minutes=service.duration)
                if data['slot'] in free_slots(staff, data['day'], service.duration):
                    client = business.clients.filter(phone=data['phone']).first()
                    if client is None:
                        client = Client.objects.create(business=business, name=data['name'], phone=data['phone'])
                    booking = Booking.objects.create(public_origin=True,business=business, client=client, service=service, staff=staff, start=start, end=end, duration=service.duration, price=service.price)
                    enqueue(booking, 'new')
                    request.session['slotix_confirmation'] = {'token': customer_token(booking), 'slug': slug, 'service': service.name, 'staff': staff.name, 'start': timezone.localtime(start).strftime('%d.%m.%Y %H:%M')}
                    return redirect('public_booking_done', slug=slug)
                form.add_error('slot', 'Время уже недоступно. Выберите другое.')
    else:
        form = PublicBookingForm(business=business, selection=selection, initial={'service': selection.get('service'), 'staff': selection.get('staff'), 'day': selection.get('day', timezone.localdate())})
    return render(request, 'public_booking.html', {'business': business, 'form': form})


@never_cache
def public_booking_done(request, slug):
    business = get_object_or_404(Business, slug=slug)
    confirmation = request.session.get('slotix_confirmation', {})
    if confirmation.get('slug') != slug:
        return redirect('public_booking', slug=slug)
    return render(request, 'public_booking.html', {'business': business, 'confirmation': confirmation})
