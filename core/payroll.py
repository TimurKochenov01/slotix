from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4
from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Sum, F
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from .models import Business, Staff, Booking, Expense, PayrollAccrual, PayrollPayment, GroupSession, GroupParticipant, RepairOrder
from .modules import module_rows, feature_enabled
from .workspaces import active_business
from .payroll_calc import calculated_amount, work_summary

class AccrualForm(forms.Form):
    staff = forms.ModelChoiceField(queryset=Staff.objects.none(), label='Сотрудник')
    month = forms.DateField(label='Месяц (любая дата месяца)',widget=forms.DateInput(attrs={'type':'date'}))
    kind = forms.ChoiceField(label='Тип начисления')
    value = forms.DecimalField(label='Оклад / процент / ставка за услугу',min_value=Decimal('0.01'),max_digits=10,decimal_places=2)

class PaymentForm(forms.Form):
    token=forms.UUIDField(required=False)
    amount = forms.DecimalField(min_value=Decimal('0.01'),max_digits=12,decimal_places=2)

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def payroll(request):
    b=active_business(request)
    if not b or not b.setup_completed or not any(r['key']=='payroll' and r['selected'] for r in module_rows(b)):
        return redirect('module_settings')
    staff_enabled=any(r['key']=='staff' and r['selected'] for r in module_rows(b))
    action=request.POST.get('action')
    form=AccrualForm(request.POST if action=='accrue' else None,initial={'month':timezone.localdate().replace(day=1)})
    form.fields['staff'].queryset=Staff.objects.filter(business=b,active=True)
    form.fields['kind'].choices=[(k,v) for k,v in PayrollAccrual._meta.get_field('kind').choices if feature_enabled(b,'payroll',k)]
    if feature_enabled(b,'staff','commissions'):
        form.fields['kind'].choices=list(form.fields['kind'].choices)+[('services','Процент от услуг из карточки сотрудника')]
        if request.POST.get('kind')=='services':form.fields['value'].required=False
    error=''
    if request.method=='POST' and b.access_active:
        with transaction.atomic():
            Business.objects.filter(pk=b.pk).update(name=F("name"))
            Business.objects.select_for_update().get(pk=b.pk)
            if action=='accrue' and staff_enabled and form.is_valid():
                d=form.cleaned_data; month=d['month'].replace(day=1); kind=d['kind']; value=d['value']
                if kind=='services':value=d['staff'].commission
                amount=calculated_amount(b,d['staff'],month,kind,value)
                existing=PayrollAccrual.objects.filter(business=b,staff=d['staff'],month=month,kind=kind).first()
                if kind=='percent' and value>100: error='Процент не может превышать 100.'
                elif kind in ('services','percent') and PayrollAccrual.objects.filter(business=b,staff=d['staff'],month=month,kind__in=('services','percent')).exclude(kind=kind).exists():error='Уже есть процентное начисление за месяц.'
                elif amount<=0 or amount>Decimal('9999999999.99'): error='Некорректная сумма начисления.'
                elif existing: error='Начисление уже существует. Используйте обновление расчёта.'
                else:
                    PayrollAccrual.objects.create(business=b,staff=d['staff'],month=month,kind=kind,amount=amount,rate=value)
                    return redirect('payroll')
            elif action=='refresh' and staff_enabled:
                a=get_object_or_404(PayrollAccrual.objects.select_for_update(),business=b,pk=request.POST.get('pk'))
                if a.rate is None: error='Для старого начисления ставка не сохранена.'
                else:
                    amount=calculated_amount(b,a.staff,a.month,a.kind,a.rate)
                    if amount<a.paid: error='Новый расчёт меньше уже выплаченной суммы.'
                    elif amount>Decimal('9999999999.99'): error='Сумма превышает допустимый предел.'
                    else:
                        a.amount=amount; a.save(update_fields=['amount'])
                        return redirect('payroll')
            elif action=='pay':
                p=PaymentForm(request.POST)
                a=get_object_or_404(PayrollAccrual.objects.select_for_update(),business=b,pk=request.POST.get('pk'))
                if p.is_valid() and p.cleaned_data.get('token') and PayrollPayment.objects.filter(token=str(p.cleaned_data['token'])).exists(): return redirect('payroll')
                if not p.is_valid() or p.cleaned_data['amount']>a.balance: error='Введите сумму не больше остатка задолженности.'
                else:
                    token=str(p.cleaned_data['token']) if p.cleaned_data.get('token') else None
                    if token and PayrollPayment.objects.filter(token=token).exists(): return redirect('payroll')
                    amount=p.cleaned_data['amount']; day=timezone.localdate()
                    expense=Expense.objects.create(business=b,day=day,title=('Зарплата: '+a.staff.name)[:150],amount=amount)
                    PayrollPayment.objects.create(accrual=a,expense=expense,amount=amount,day=day,token=token)
                    a.paid+=amount; a.save(update_fields=['paid'])
                    return redirect('payroll')
    items=PayrollAccrual.objects.filter(business=b).select_related('staff').prefetch_related('payments').order_by('-month','staff__name')
    for a in items:
        a.payment_token=uuid4()
        a.work_rows=work_summary(b,a.staff,a.month)
        a.current_amount=calculated_amount(b,a.staff,a.month,a.kind,a.rate) if a.rate is not None else a.amount
    return render(request,'payroll.html',{'business':b,'form':form,'items':items,'error':error,'staff_enabled':staff_enabled,'balance':sum((a.balance for a in items),Decimal(0))})
