from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4
from django import forms
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from .models import Business, ClientPass, PassAttendance, PassPayment, GroupParticipant
from .modules import core_enabled, feature_enabled, module_rows

ZERO=Decimal(0)
money=forms.DecimalField(max_digits=10,decimal_places=2,min_value=ZERO)

def total_paid(obj):
    return sum((p.amount for p in obj.payments.all()),ZERO)

class PassForm(forms.ModelForm):
    paid=forms.DecimalField(label='Получено при продаже (пусто — вся стоимость)',required=False,max_digits=10,decimal_places=2,min_value=ZERO)
    method=forms.ChoiceField(label='Способ оплаты',choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод')])
    token=forms.UUIDField(widget=forms.HiddenInput)
    class Meta:
        model=ClientPass
        fields=['client','name','remaining','price','expiry']
        labels={'client':'Клиент','name':'Название','remaining':'Количество посещений','price':'Стоимость, ₽','expiry':'Действует до'}
        widgets={'expiry':forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d')}
    def clean(self):
        d=super().clean()
        if d.get('expiry') and d['expiry']<timezone.localdate(): raise forms.ValidationError('Срок уже истёк.')
        if d.get('paid') is not None and d.get('price') is not None and d['paid']>d['price']: raise forms.ValidationError('Оплата превышает стоимость.')
        return d

def passes(request,b):
    if not any(r['key']=='passes' and r['selected'] for r in module_rows(b)): return redirect('module_settings')
    writable=b.access_active and core_enabled(b,'clients')
    freeze=feature_enabled(b,'passes','freeze')
    attendance=feature_enabled(b,'passes','attendance')
    action=request.POST.get('action')
    form=PassForm(request.POST if action=='add' else None,initial={'token':uuid4(),'method':'cash'})
    form.fields['client'].queryset=b.clients.all()
    if not feature_enabled(b,'passes','expiry'): form.fields.pop('expiry')
    error=''
    if request.method=='POST' and writable:
        try:
            with transaction.atomic():
                Business.objects.filter(pk=b.pk).update(name=F("name"))
                Business.objects.select_for_update().get(pk=b.pk)
                if action=='add':
                    if form.is_valid():
                        d=form.cleaned_data
                        key=str(d['token'])
                        if PassPayment.objects.filter(token=key).exists(): return redirect('extended_module',key='passes')
                        # A zero-value issuance also gets its own idempotency key.
                        obj=form.save(commit=False); obj.business=b; obj.visit_value=(obj.price/Decimal(obj.remaining)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP); obj.save()
                        PassPayment.objects.create(subscription=obj,amount=obj.price if d['paid'] is None else d['paid'],method=d['method'],token=key)
                        return redirect('extended_module',key='passes')
                else:
                    obj=get_object_or_404(ClientPass.objects.select_for_update(),business=b,pk=request.POST.get('pk'))
                    if action=='pay':
                        key=str(forms.UUIDField().clean(request.POST.get('token')))
                        if PassPayment.objects.filter(token=key).exists(): return redirect('extended_module',key='passes')
                        amount=money.clean(request.POST.get('amount'))
                        method=forms.ChoiceField(choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод')]).clean(request.POST.get('method'))
                        if amount<=0 or amount>obj.price-total_paid(obj): raise ValueError('Сумма превышает задолженность или равна нулю.')
                        PassPayment.objects.create(subscription=obj,amount=amount,method=method,token=key)
                    elif action in ('freeze','unfreeze') and freeze:
                        obj.frozen=action=='freeze'; obj.save(update_fields=['frozen'])
                    elif action=='use' and attendance:
                        key=str(forms.UUIDField().clean(request.POST.get('token')))
                        if PassAttendance.objects.filter(token=key).exists(): return redirect('extended_module',key='passes')
                        if obj.frozen or (obj.expiry and obj.expiry<timezone.localdate()) or not ClientPass.objects.filter(pk=obj.pk,remaining__gt=0).update(remaining=F('remaining')-1):
                            raise ValueError('Абонемент недоступен.')
                        PassAttendance.objects.create(subscription=obj,token=key)
                    elif action=='undo' and attendance:
                        visit=get_object_or_404(obj.attendance,pk=request.POST.get('attendance_id'))
                        if GroupParticipant.objects.filter(attendance=visit).exists(): raise ValueError('Отмените посещение в групповом занятии.')
                        visit.delete()
                        ClientPass.objects.filter(pk=obj.pk).update(remaining=F('remaining')+1)
                    else: raise ValueError('Операция недоступна.')
                    return redirect('extended_module',key='passes')
        except (ValueError,forms.ValidationError) as exc: error=str(exc)
    items=ClientPass.objects.filter(business=b).select_related('client').prefetch_related('payments','attendance').order_by('-pk')
    query=request.GET.get('q','').strip()[:120]
    if query: items=items.filter(Q(name__icontains=query)|Q(client__name__icontains=query))
    mode=request.GET.get('status','all')
    today=timezone.localdate()
    if mode=='active': items=items.filter(frozen=False,remaining__gt=0).filter(Q(expiry__isnull=True)|Q(expiry__gte=today))
    elif mode=='frozen': items=items.filter(frozen=True)
    elif mode=='expired': items=items.filter(Q(expiry__lt=today)|Q(remaining=0))
    for obj in items:
        obj.received=total_paid(obj)
        obj.debt=obj.price-obj.received
        obj.available=not obj.frozen and obj.remaining>0 and (not obj.expiry or obj.expiry>=today)
        obj.token=uuid4()
        obj.visits=[(v,not hasattr(v,'groupparticipant')) for v in obj.attendance.all()]
    return render(request,'passes.html',dict(business=b,form=form,items=items,writable=writable,freeze=freeze,attendance=attendance,error=error,query=query,mode=mode))
