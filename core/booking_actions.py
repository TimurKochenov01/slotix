from .workspaces import active_business
from datetime import date, datetime, timedelta
from django import forms
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods
from django.views.decorators.clickjacking import xframe_options_exempt
from .models import Booking, Business, Expense
from .availability import free_slots
from .notifications import enqueue
from .security import rate_limit
from .materials import sync, restore
from django.core.exceptions import ValidationError
from django.contrib import messages

SALT = 'slotix.customer.booking.v1'

def customer_token(booking):
    return signing.dumps([booking.pk, booking.business_id, booking.client_id], salt=SALT)

@login_required(login_url='/')
@require_POST
def booking_action(request, pk):
    with transaction.atomic():
        business = get_object_or_404(Business, owner=request.user, pk=getattr(active_business(request), "pk", None))
        Business.objects.filter(pk=business.pk).update(name=F('name'))
        booking = get_object_or_404(Booking, pk=pk, business=business)
        if not business.access_active:return redirect('subscription')
        day = timezone.localtime(booking.start).date()
        action = request.POST.get('action')
        if action=='payment':
            from .booking_payments import accept
            from uuid import UUID
            try:
                accept(business,pk,request.POST.get('amount'),request.POST.get('method'),UUID(request.POST.get('token','')).hex)
                messages.success(request,'Оплата записана.')
            except ValueError as exc:messages.error(request,str(exc))
            return redirect('/?day='+str(day)+'#bookings')
        if action in ('delete','cancel') and booking.payments.exists():
            messages.error(request,'Запись с оплатой нельзя отменить или удалить.')
            return redirect('/?day=' + str(day) + '#bookings')
        if action == 'delete':
            restore(booking)
            booking.delete()
            messages.success(request,'Запись удалена.')
        elif action == 'cancel' and booking.status in ('planned','done'):
            restore(booking)
            booking.status = 'cancelled'
            booking.save(update_fields=['status'])
            enqueue(booking, 'cancelled')
            messages.success(request,'Запись отменена.')
        elif action == 'done' and booking.status == 'planned':
            try:
                with transaction.atomic():
                    booking.status = 'done'
                    booking.save(update_fields=['status'])
                    sync(booking, 'planned', booking.service_id)
                    messages.success(request,'Запись завершена.')
            except ValidationError as exc:
                messages.error(request, '; '.join(exc.messages))
    return redirect('/?day=' + str(day) + '#bookings')

@require_http_methods(['GET', 'POST'])
def customer_manage(request, token):
    from django.http import Http404
    try:
        pk, business_id, client_id = signing.loads(token, salt=SALT)
    except (signing.BadSignature, ValueError, TypeError):
        raise Http404
    error = ''
    with transaction.atomic():
        if request.method == 'POST':
            limited = rate_limit(request, 'customer-manage', 20)
            if limited is not None:
                return limited
            Business.objects.filter(pk=business_id).update(name=F('name'))
        booking = get_object_or_404(Booking.objects.select_related('business','staff','service'), pk=pk, business_id=business_id, client_id=client_id)
        today = timezone.localdate()
        try:
            day = date.fromisoformat((request.POST if request.method == 'POST' else request.GET).get('day', str(timezone.localtime(booking.start).date())))
        except ValueError:
            day = today
        valid_day = today <= day <= today + timedelta(days=60)
        from .modules import feature_enabled
        editable = booking.status == 'planned' and booking.start > timezone.now() and not booking.payments.exists()
        cancellable=editable and feature_enabled(booking.business,'online','cancel')
        movable = editable and feature_enabled(booking.business,'online','reschedule') and booking.business.access_active and booking.business.online_booking and booking.staff_id and booking.service_id and booking.staff.active and booking.service.active and booking.staff.services.filter(pk=booking.service_id).exists()
        slots = free_slots(booking.staff, day, booking.duration, booking.pk) if movable and valid_day else []
        if request.method == 'POST' and editable:
            action = request.POST.get('action')
            if action == 'cancel' and cancellable:
                booking.status = 'cancelled'
                booking.save(update_fields=['status'])
                enqueue(booking, 'cancelled')
                return redirect('customer_manage', token=token)
            if action == 'move' and movable and request.POST.get('slot') in slots:
                booking.start = timezone.make_aware(datetime.combine(day, datetime.strptime(request.POST['slot'], '%H:%M').time()))
                booking.end = booking.start + timedelta(minutes=booking.duration)
                booking.save(update_fields=['start','end'])
                enqueue(booking, 'changed')
                return redirect('customer_manage', token=token)
            error = 'Время недоступно. Выберите другое.'
    response = render(request, 'customer_manage.html', dict(booking=booking, day=day, today=today, max_day=today+timedelta(days=60), slots=slots, editable=cancellable, movable=movable,show_deposit=feature_enabled(booking.business,"online","deposit") and not booking.payments.exists(), error=error))
    response['Cache-Control'] = 'no-store'
    response['Referrer-Policy'] = 'no-referrer'
    return response

class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = ['day','title','amount','planned']
        widgets = {'day': forms.DateInput(attrs={'type':'date'}, format='%Y-%m-%d')}

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def expenses(request):
    business = get_object_or_404(Business, owner=request.user, pk=getattr(active_business(request), "pk", None))
    form = ExpenseForm(request.POST or None, initial={'day':timezone.localdate()})
    if request.method == 'POST':
        if request.POST.get('delete'):
            expense=get_object_or_404(Expense, business=business, pk=request.POST['delete'], payrollpayment__isnull=True)
            if hasattr(expense,'operation'):
                return render(request,'expenses.html',{'form':ExpenseForm(),'expenses':business.expenses.order_by('-day','-pk'),'linked_error':True})
            expense.delete()
            return redirect('expenses')
        if form.is_valid():
            obj = form.save(commit=False)
            obj.business = business
            obj.save()
            return redirect('expenses')
    return render(request,'expenses.html',{'form':form,'expenses':business.expenses.order_by('-day','-pk')})
