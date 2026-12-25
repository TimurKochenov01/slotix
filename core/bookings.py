from .workspaces import active_business
from .industry import LABELS
from .notifications import enqueue
from datetime import timedelta, date
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.clickjacking import xframe_options_exempt
from django.utils import timezone
from django.db import transaction
from django.db.models import Sum, F
from .models import Business, Client, Service, Staff, Booking, StaffSchedule
from .system40 import tune
from django import forms
from django.http import JsonResponse
from django.db.models.deletion import ProtectedError
from .availability import fits_schedule, free_slots
from .materials import sync
from django.core.exceptions import ValidationError

class StaffForm(forms.ModelForm):

    class Meta:
        model = Staff
        fields = ['name', 'services', 'active','commission']
        widgets = {'services': forms.CheckboxSelectMultiple()}

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['services'].queryset = Service.objects.filter(business=business)
        self.fields['services'].label = LABELS.get(business.business_type, LABELS['solo'])['services']
        from .modules import core_enabled
        if not core_enabled(business,'services'): self.fields.pop('services')

        tune(self,business,'staff')

    def clean_commission(self):
        return self.cleaned_data.get('commission') or 0

class BookingForm(forms.ModelForm):
    new_client_name = forms.CharField(label='Имя клиента', max_length=120, required=False)
    new_client_phone = forms.CharField(label='Телефон', max_length=40, required=False)
    manual_service = forms.CharField(label='Название работы', max_length=120, required=False)
    manual_duration = forms.IntegerField(label='Длительность, мин', min_value=1, max_value=1440, required=False)
    manual_price = forms.DecimalField(label='Стоимость, ₽', min_value=0, max_digits=10, decimal_places=2, required=False)

    class Meta:
        model = Booking
        fields = ['client','service','staff','start','status']
        widgets = {'start': forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type':'datetime-local'})}

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        from .modules import core_enabled, module_rows
        self.business = business
        self.clients_on = core_enabled(business,'clients')
        self.services_on = core_enabled(business,'services')
        self.staff_on = any(r['key']=='staff' and r['selected'] for r in module_rows(business))
        for key, model, enabled in [('client',Client,self.clients_on),('service',Service,self.services_on),('staff',Staff,self.staff_on)]:
            self.fields[key].queryset = model.objects.filter(business=business)
            self.fields[key].required = enabled and key != 'client'
            if not enabled: self.fields.pop(key)
        if self.services_on:
            for key in ('manual_service','manual_duration','manual_price'): self.fields.pop(key)
        else:
            for key in ('manual_service','manual_duration','manual_price'): self.fields[key].required = True
        from .modules import feature_enabled
        if self.services_on and feature_enabled(business,'bookings','custom_price'):
            self.fields['manual_price']=forms.DecimalField(label='Индивидуальная цена, ₽',required=False,min_value=0,max_digits=10,decimal_places=2)
        if feature_enabled(business,'bookings','buffer'):
            self.fields['buffer_minutes']=forms.IntegerField(label='Интервал между записями в этой CRM, мин',min_value=0,max_value=240,required=False,initial=business.module_preferences.get('_buffer',15))
        tune(self,business,'bookings')
        from .adaptive import contact
        self.contact=contact(business,'bookings')
        if not self.contact:
            self.clients_on=False
            for k in ('client','new_client_name','new_client_phone'):self.fields.pop(k,None)
        self.fields['start'].input_formats = ['%Y-%m-%dT%H:%M']
        if self.instance.pk:
            self.initial.update(new_client_name=self.instance.display_client,new_client_phone=self.instance.display_phone,manual_service=self.instance.display_service,manual_duration=self.instance.duration,manual_price=self.instance.price)
        self.order_fields(['client','new_client_name','new_client_phone','service','manual_service','manual_duration','manual_price','staff','start','status'])

    def clean(self):
        d = super().clean()
        if self.contact and self.clients_on and self.business.module_preferences.get('_layouts',{}).get('bookings',{}).get('fields',{}).get('new_client_name',{}).get('required',True) and not d.get('client') and not d.get('new_client_name'):
            self.add_error('new_client_name','Введите имя клиента.')
        if d.get('client') and d.get('new_client_name') and d['client'].name.casefold() != d['new_client_name'].casefold(): d['client']=None
        t, service, staff = d.get('start'), d.get('service'), d.get('staff')
        if not t or self.errors: return d
        if self.instance.pk and not self.staff_on:staff=self.instance.staff
        if self.instance.pk and not self.services_on and self.instance.service_id:
            if (d.get('manual_service'),d.get('manual_duration'),d.get('manual_price'))!=(self.instance.display_service,self.instance.duration,self.instance.price):
                raise forms.ValidationError('Для изменения связанной услуги включите раздел «Услуги».')
        duration = (self.instance.duration if self.instance.pk and self.instance.service_id == service.pk else service.duration) if service else d.get('manual_duration')
        if not duration: return d
        end = t + timedelta(minutes=duration)
        unchanged = self.instance.pk and self.instance.start == t and self.instance.end == end and self.instance.staff_id == getattr(staff,'pk',None) and self.instance.service_id == getattr(service,'pk',None) and self.instance.status != 'cancelled'
        if d.get('status') == 'planned' and not unchanged:
            if t < timezone.now(): raise forms.ValidationError('Нельзя создать запись в прошлом.')
            if service and not service.active or staff and not staff.active: raise forms.ValidationError('Выберите активные параметры.')
            if staff and service and not staff.services.filter(pk=service.pk).exists(): raise forms.ValidationError('Сотрудник не оказывает эту услугу.')
            if staff and not fits_schedule(staff,t,end): raise forms.ValidationError('Время вне рабочего графика.')
        if d.get('buffer_minutes') is not None:self.business.module_preferences['_buffer']=d['buffer_minutes']
        if d.get('status') != 'cancelled':
            from .resource_schedule import staff_busy
            if staff_busy(self.business,staff,t,end,booking=self.instance.pk):
                raise forms.ValidationError('Это время уже занято записью, занятием или выездом.')
        return d

def booking_context(request, business):
    from django.db.models import Q
    today = timezone.localdate()
    period = request.GET.get('booking_period', 'day')
    error = ''
    try:
        day = date.fromisoformat(request.GET.get('day', str(today)))
        start = end = day
        if period == 'tomorrow': start = end = today + timedelta(days=1)
        elif period == 'week': start, end = today, today + timedelta(days=6)
        elif period == 'month': start, end = today, today + timedelta(days=29)
        elif period == 'custom':
            start = date.fromisoformat(request.GET.get('booking_start',''))
            end = date.fromisoformat(request.GET.get('booking_end',''))
        if not 0 <= (end-start).days <= 365: raise ValueError
    except (ValueError, OverflowError):
        day = start = end = today
        error = 'Укажите корректный период до 366 дней.'
    qs = Booking.objects.filter(business=business) if business else Booking.objects.none()
    daily = qs.filter(start__date=today).exclude(status='cancelled')
    records = qs.filter(start__date__range=(start,end))
    staff_id = request.GET.get('filter_staff','')
    service_id = request.GET.get('filter_service','')
    status = request.GET.get('filter_status','')
    query = request.GET.get('booking_q','').strip()[:120]
    from .adaptive import contact,enabled
    show_contact=contact(business,'bookings')
    if not enabled(business,'staff'):staff_id=''
    if not enabled(business,'services'):service_id=''
    if not show_contact:query=''
    if staff_id.isdigit(): records = records.filter(staff_id=staff_id)
    if service_id.isdigit(): records = records.filter(service_id=service_id)
    if status in ('planned','done','cancelled'): records = records.filter(status=status)
    if query:
        from .text_search import matches
        records=records.filter(pk__in=matches(records.values_list('pk','client__name','client__phone','client_name','client_phone').iterator(),query))
    from .analytics import analytics_context
    from .modules import core_enabled
    revenue=analytics_context(business,{'period':'today'})['revenue'] if core_enabled(business,'finance') else 0
    from .modules import feature_enabled
    from uuid import uuid4
    from .list_pages import paginate
    page,pager=paginate(request,records.select_related('client','service','staff').prefetch_related('payments').order_by('start','pk'),'booking_page','#bookings')
    appointments=list(page)
    deposits=feature_enabled(business,'bookings','deposit')
    online_deposit=feature_enabled(business,'online','deposit')
    for obj in appointments:
        obj.received=sum(p.amount for p in obj.payments.all())
        obj.to_pay=obj.price-obj.received
        obj.can_pay=obj.to_pay>0 and (obj.status=='done' or deposits and obj.status=='planned')
        obj.pay_token=uuid4().hex
        if online_deposit and obj.public_origin and obj.service_id:
            obj.advance_due=max(0,min(obj.service.deposit,obj.price)-obj.received)
    return dict(booking_contact=show_contact,booking_day=day, prev_day=start-timedelta(days=1), next_day=end+timedelta(days=1), booking_start=start, booking_end=end, booking_period=period, booking_error=error, filter_staff=staff_id, filter_service=service_id, filter_status=status, booking_q=query, filter_staff_list=Staff.objects.filter(business=business), filter_service_list=Service.objects.filter(business=business), bookings=appointments, booking_pager=pager, today_count=daily.count(), today_revenue=revenue, upcoming=qs.filter(start__gte=timezone.now(),status='planned')[:5])

@login_required(login_url='/')
@xframe_options_exempt
def staff_list(request):
    mode=request.GET.get('staff_filter','all')
    if mode not in ('all','active','inactive'): mode='all'
    qs=Staff.objects.filter(business=active_business(request))
    if mode!='all': qs=qs.filter(active=mode=='active')
    return render(request,'staff_list.html',{'staff_list':qs,'staff_filter':mode})

@login_required(login_url='/')
@xframe_options_exempt
def staff_edit(request, pk=None):
    b = active_business(request)
    if not b:
        return redirect('/#settings')
    obj = get_object_or_404(Staff, business=b, pk=pk) if pk else None
    if request.method=='POST' and not b.access_active:return redirect('subscription')
    if request.method == 'POST' and request.POST.get('action') == 'delete_staff' and obj:
        with transaction.atomic():
            Business.objects.filter(pk=b.pk).update(name=F('name'))
            obj = get_object_or_404(Staff, business=b, pk=pk)
            if Booking.objects.filter(staff=obj, status='planned', end__gt=timezone.now()).exists():
                return render(request, 'staff_delete.html', {'staff': obj, 'blocked': True}, status=409)
            if Booking.objects.filter(staff=obj).exists():
                obj.active = False
                obj.save(update_fields=['active'])
            else:
                try:
                    with transaction.atomic():
                        obj.delete()
                except ProtectedError:
                    obj.active = False
                    obj.save(update_fields=['active'])
        return redirect('staff_list')
    if request.method == 'GET' and request.GET.get('action') == 'delete_staff' and obj:
        return render(request, 'staff_delete.html', {'staff': obj})
    form = StaffForm(request.POST or None, business=b, instance=obj)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.business = b
        obj.save()
        form.save_m2m()
        return redirect('staff_list')
    return render(request, 'booking_form.html', {'form': form, 'heading': 'Сотрудник', 'back': '/bookings/staff/', 'staff_obj': obj})

@login_required(login_url='/')
@xframe_options_exempt
def booking_edit(request, pk=None):
    b = active_business(request)
    if not b:
        return redirect('/#settings')
    with transaction.atomic():
        if request.method == 'POST':
            # Блокируем параллельные записи в рамках бизнеса.
            Business.objects.filter(pk=b.pk).update(name=F('name'))
        if request.method == "POST":
            b.refresh_from_db()
        if request.method=='POST' and not b.access_active:
            return redirect("subscription")
        obj = get_object_or_404(Booking, business=b, pk=pk) if pk else None
        old_service = obj.service_id if obj else None
        old_state = (obj.start, obj.staff_id, obj.service_id, obj.status) if obj else None
        lead=None
        if not obj and request.GET.get('lead','').isdigit():
            from .models import CustomRecord
            lead=CustomRecord.objects.filter(pk=request.GET['lead'],section__business=b,section__template_key='preset:leads',archived=False,section__archived=False).first()
            if lead and not b.module_preferences.get(lead.section.nav_key,True):lead=None
        form = BookingForm(request.POST or None, business=b, instance=obj)
        if lead and not form.is_bound:
            form.initial.update(client=lead.values.get('client'),staff=lead.values.get('staff'),new_client_phone=lead.values.get('contact') or '')

        if request.method == 'POST' and form.is_valid():
            obj = form.save(commit=False)
            obj.business = b
            data = form.cleaned_data
            if form.contact:
                name = data.get('new_client_name','').strip()
                phone = data.get('new_client_phone',obj.client_phone).strip()
                obj.client = data.get('client') if form.clients_on else (obj.client if obj.client_id and obj.display_client.casefold()==name.casefold() else None)
                if form.clients_on and name and not obj.client:
                    obj.client = next((c for c in Client.objects.filter(business=b) if c.name.casefold()==name.casefold() and (not phone or c.phone==phone)),None)
                    if obj.client is None: obj.client=Client.objects.create(business=b,name=name,phone=phone)
                obj.client_name = obj.client.name if obj.client_id else name
                obj.client_phone = obj.client.phone if obj.client_id else phone
            if form.services_on:obj.service = data.get('service')
            if form.staff_on:obj.staff = data.get('staff')
            obj.service_name = obj.service.name if obj.service_id else data['manual_service']
            if not obj.service_id:
                obj.duration, obj.price = data['manual_duration'], data['manual_price']
            elif old_service != obj.service_id:
                obj.duration, obj.price = obj.service.duration, obj.service.price
            if obj.service_id and data.get('manual_price') is not None:obj.price=data['manual_price']
            obj.end = obj.start + timedelta(minutes=obj.duration)
            try:
                if pk and obj.payments.exists():
                    original=Booking.objects.get(pk=pk,business=b)
                    if (obj.status!=original.status and not (original.status=='planned' and obj.status=='done')) or any(getattr(obj,k)!=getattr(original,k) for k in ('price','client_id','service_id','start','staff_id')):
                        raise ValidationError('Оплаченную запись нельзя изменять.')
                with transaction.atomic():
                    if data.get('buffer_minutes') is not None:
                        b.module_preferences['_buffer']=data['buffer_minutes']
                        b.save(update_fields=['module_preferences'])
                    obj.save()
                    sync(obj, old_state[3] if old_state else None, old_service)
            except ValidationError as exc:
                transaction.set_rollback(True)
                form.add_error(None, exc)
                return render(request, 'booking_form.html', {'form': form, 'heading': 'Запись', 'back': '/#bookings', 'show_slots': form.services_on and form.staff_on, 'booking_form': True, 'booking_pk': pk or ''})
            if old_state:
                if obj.status == 'cancelled' and old_state[3] != 'cancelled':
                    enqueue(obj, 'cancelled')
                elif obj.status == 'planned' and old_state != (obj.start, obj.staff_id, obj.service_id, obj.status):
                    enqueue(obj, 'changed')
            return redirect('/?day=' + str(timezone.localtime(obj.start).date()) + '#bookings')
    return render(request, 'booking_form.html', {'form': form, 'heading': 'Запись', 'back': '/#bookings', 'show_slots': form.services_on and form.staff_on, 'booking_form': True, 'booking_pk': pk or ''})

class StaffScheduleForm(forms.ModelForm):

    class Meta:
        model = StaffSchedule
        fields = ['is_working', 'start_time', 'end_time', 'break_start', 'break_end']
        widgets = {field: forms.TimeInput(format='%H:%M', attrs={'type': 'time'}) for field in ['start_time', 'end_time', 'break_start', 'break_end']}

    def clean(self):
        data = super().clean()
        if not data.get('is_working'):
            return data
        start = data.get('start_time')
        end = data.get('end_time')
        bs = data.get('break_start')
        be = data.get('break_end')
        if start and end and (start >= end):
            raise forms.ValidationError('Конец работы должен быть позже начала.')
        if bool(bs) != bool(be):
            raise forms.ValidationError('Укажите начало и конец перерыва.')
        if bs and be and start and end:
            if not start <= bs < be <= end:
                raise forms.ValidationError('Перерыв должен быть в пределах рабочего времени.')
        return data

@login_required(login_url='/')
@xframe_options_exempt
def staff_schedule(request, pk):
    from .modules import feature_enabled
    business = active_business(request)
    staff = get_object_or_404(Staff, pk=pk, business=business)
    if not feature_enabled(business, 'staff', 'schedules'):
        return redirect('module_settings')
    if request.method == 'POST' and not business.access_active:
        return redirect('staff_list')
    schedule_forms = []
    for weekday, label in StaffSchedule.WEEKDAYS:
        obj = StaffSchedule.objects.filter(staff=staff, weekday=weekday).first()
        if obj is None:
            obj = StaffSchedule(staff=staff, weekday=weekday, is_working=weekday < 5)
        form = StaffScheduleForm(request.POST if request.method == 'POST' else None, instance=obj, prefix=f'day-{weekday}')
        schedule_forms.append((label, form))
    if request.method == 'POST':
        valid = [form.is_valid() for _, form in schedule_forms]
        if all(valid):
            with transaction.atomic():
                Business.objects.select_for_update().get(pk=business.pk, owner=request.user)
                for _, form in schedule_forms:
                    form.save()
            return redirect('staff_list')
    return render(request, 'staff_schedule.html', {'staff': staff, 'schedule_forms': schedule_forms})


@login_required(login_url='/')
def available_slots(request):
    business = active_business(request)
    if not business:
        return JsonResponse({'slots': []}, status=404)
    if request.GET.get('staff_only') == '1':
        service_id = request.GET.get('service', '')
        staff = Staff.objects.filter(business=business, active=True, services__business=business, services__active=True, services__pk=service_id).distinct().order_by('name') if service_id.isdigit() and len(service_id) <= 18 else Staff.objects.none()
        response = JsonResponse({'staff': list(staff.values('id', 'name'))})
        response['Cache-Control'] = 'no-store'
        return response
    try:
        day = date.fromisoformat(request.GET.get('day', ''))
        staff_id = int(request.GET.get('staff', ''))
        service_id = int(request.GET.get('service', ''))
        pk = int(request.GET.get('booking') or 0)
    except (ValueError, TypeError):
        return JsonResponse({'slots': []}, status=400)
    staff = get_object_or_404(Staff, business=business, pk=staff_id, active=True)
    service = get_object_or_404(Service, business=business, pk=service_id, active=True)
    if not staff.services.filter(pk=service.pk).exists():
        return JsonResponse({'slots': [], 'message': 'Мастер не оказывает эту услугу.'})
    booking = get_object_or_404(Booking, business=business, pk=pk) if pk else None
    duration = booking.duration if booking and booking.service_id == service.pk else service.duration
    return JsonResponse({'slots': free_slots(staff, day, duration, pk or None)})
