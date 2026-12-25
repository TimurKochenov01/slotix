from django.db.models import F
import uuid
from decimal import Decimal
from django import forms
from django.db import transaction
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from .models import Business, Client, LoyaltyAccount, GiftCertificate, LoyaltyOperation, WorkOrder
from .modules import module_rows, core_enabled
from .workspaces import active_business

class OperationForm(forms.Form):
    client = forms.ModelChoiceField(queryset=Client.objects.none(), label='Клиент')
    action = forms.ChoiceField(choices=[('discount','Установить скидку (%)'),('earn','Начислить бонусы'),('spend','Списать бонусы вручную'),('issue','Продать сертификат'),('redeem','Списать сертификат вручную'),('order_bonus','Оплатить заказ бонусами'),('order_gift','Оплатить заказ сертификатом'),('order_discount','Применить скидку к заказу')], label='Операция')
    amount = forms.DecimalField(min_value=0,max_digits=12,decimal_places=2,label='Сумма / процент',required=False)
    certificate = forms.ModelChoiceField(queryset=GiftCertificate.objects.none(),required=False,label='Сертификат')
    order = forms.ModelChoiceField(queryset=WorkOrder.objects.none(),required=False,label='Свободный заказ')
    expires = forms.DateField(required=False,label='Срок сертификата',widget=forms.DateInput(attrs={'type':'date'}))
    note = forms.CharField(max_length=200,required=False,label='Комментарий')
    token = forms.UUIDField(widget=forms.HiddenInput)

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def loyalty(request):
    b=active_business(request)
    if not b or not b.setup_completed: return redirect('/')
    enabled={r['key'] for r in module_rows(b) if r['selected'] and r['ready']}
    if 'loyalty' not in enabled: return redirect('module_settings')
    writable=b.access_active and core_enabled(b,'clients')
    form=OperationForm(request.POST if request.method=='POST' else None,initial={'token':uuid.uuid4()})
    form.fields['client'].queryset=Client.objects.filter(business=b)
    form.fields['certificate'].queryset=GiftCertificate.objects.filter(business=b)
    form.fields['certificate'].label_from_instance=lambda c:f'{c.code} — {c.balance} ₽'
    form.fields['order'].queryset=WorkOrder.objects.filter(business=b,client__isnull=False).exclude(status='cancelled') if 'workorders' in enabled else WorkOrder.objects.none()
    form.fields['order'].label_from_instance=lambda o:f'{o.title} — {o.display_client}'
    error=''
    if request.method=='POST' and request.POST.get('action')=='bonus_rate' and writable:
        try:
            rate=forms.DecimalField(min_value=0,max_value=100,max_digits=5,decimal_places=2).clean(request.POST.get('rate'))
            Business.objects.filter(pk=b.pk).update(loyalty_bonus_rate=rate)
            return redirect('loyalty')
        except forms.ValidationError as exc: error='Укажите процент от 0 до 100.'
    if request.method=='POST' and request.POST.get('action')!='bonus_rate' and writable and form.is_valid():
        d=form.cleaned_data
        try:
            with transaction.atomic():
                Business.objects.filter(pk=b.pk).update(name=F("name"))
                Business.objects.select_for_update().get(pk=b.pk)
                if LoyaltyOperation.objects.filter(token=d['token']).exists(): return redirect('loyalty')
                c=d['client']; a,_=LoyaltyAccount.objects.get_or_create(client=c)
                a=LoyaltyAccount.objects.select_for_update().get(pk=a.pk)
                kind=d['action']; amount=d['amount'] or Decimal(0); cert=None; note=d['note']; order=None
                if kind.startswith('order_'):
                    if not d['order']: raise ValueError('Выберите заказ.')
                    order=WorkOrder.objects.select_for_update().get(pk=d['order'].pk,business=b,client=c)
                    if order.status=='cancelled': raise ValueError('Заказ отменён.')
                    note=f'Заказ №{order.pk}. '+note
                if kind=='discount':
                    if amount>100: raise ValueError('Скидка не может превышать 100%.')
                    a.discount=amount
                elif kind=='order_discount':
                    if order.paid or order.status=='done' or LoyaltyOperation.objects.filter(business=b,kind=kind,note__startswith=f'Заказ №{order.pk}. ').exists(): raise ValueError('Скидка уже применена или заказ оплачен/завершён.')
                    amount=(order.price*a.discount/100).quantize(Decimal('.01'))
                    order.price-=amount; order.save(update_fields=['price'])
                else:
                    if amount<=0: raise ValueError('Укажите положительную сумму.')
                    if kind=='earn': a.balance+=amount
                    elif kind in ('spend','order_bonus'):
                        if amount>a.balance: raise ValueError('Недостаточно бонусов.')
                        a.balance-=amount
                    elif kind=='issue':
                        if not d['expires'] or d['expires']<timezone.localdate(): raise ValueError('Укажите действующий срок.')
                        cert=GiftCertificate.objects.create(business=b,client=c,code=uuid.uuid4().hex,nominal=amount,balance=amount,expires=d['expires'])
                    elif kind in ('redeem','order_gift'):
                        if not d['certificate']: raise ValueError('Выберите сертификат.')
                        cert=GiftCertificate.objects.select_for_update().get(pk=d['certificate'].pk,business=b,client=c)
                        if cert.expires<timezone.localdate() or cert.balance<amount: raise ValueError('Сертификат просрочен или недостаточно средств.')
                        cert.balance-=amount; cert.save(update_fields=['balance'])
                    if order:
                        if amount>order.debt: raise ValueError('Сумма превышает задолженность.')
                        # Noncash redemption reduces outstanding invoice, not cash receipts.
                        order.price-=amount; order.save(update_fields=['price'])
                a.save()
                LoyaltyOperation.objects.create(business=b,client=c,certificate=cert,kind=kind,amount=amount,note=note[:200],token=d['token'])
            return redirect('loyalty')
        except (ValueError, WorkOrder.DoesNotExist, GiftCertificate.DoesNotExist) as exc:
            error=str(exc) or 'Объект не принадлежит выбранному клиенту.'
    return render(request,'loyalty.html',{'form':form,'business':b,'writable':writable,'error':error,'accounts':LoyaltyAccount.objects.filter(client__business=b).select_related('client'),'certificates':GiftCertificate.objects.filter(business=b).select_related('client'),'operations':LoyaltyOperation.objects.filter(business=b).select_related('client').order_by('-pk')[:100]})
