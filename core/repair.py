import uuid
from decimal import Decimal
from django import forms
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from .models import Business, Vehicle, Staff, Room, StockProduct, StockMovement, RepairOrder, RepairPart, RepairPayment, RentalSession, GroupSession
from .modules import module_rows, core_enabled
from .workspaces import active_business
from .resource_schedule import room_busy

class OrderForm(forms.ModelForm):
    class Meta:
        model=RepairOrder
        fields=['vehicle','staff','post','title','labor','deadline','notes']
        labels={'vehicle':'Автомобиль','staff':'Ответственный','post':'Ремонтный пост','deadline':'Срок','notes':'Комментарий'}
        widgets={'deadline':forms.DateInput(attrs={'type':'date'})}

class PartForm(forms.Form):
    product=forms.ModelChoiceField(queryset=StockProduct.objects.none(),label='Запчасть')
    quantity=forms.IntegerField(min_value=1,label='Количество')
    price=forms.DecimalField(required=False,min_value=0,max_digits=10,decimal_places=2,label='Цена за единицу (пусто — розничная цена склада)')

class PaymentForm(forms.Form):
    amount=forms.DecimalField(min_value=Decimal('.01'),max_digits=12,decimal_places=2,label='Сумма оплаты')
    token=forms.UUIDField(widget=forms.HiddenInput)
    method=forms.ChoiceField(choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод'),('unknown','Не указан')],required=False)

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def repair_orders(request):
    b=active_business(request)
    if not b or not b.setup_completed: return redirect('/')
    enabled={r['key'] for r in module_rows(b) if r['selected']}
    if 'orders' not in enabled: return redirect('module_settings')
    writable=b.access_active
    create_allowed='vehicles' in enabled and core_enabled(b,'clients')
    action=request.POST.get('action')
    form=OrderForm(request.POST if action=='add' else None)
    form.fields['vehicle'].queryset=Vehicle.objects.filter(business=b,client__business=b)
    form.fields['vehicle'].label_from_instance=lambda v: f'{v.name} {v.plate} — {v.client.name}'
    for field,key,model in [('staff','staff',Staff),('post','rooms',Room)]:
        if key not in enabled: form.fields.pop(field)
        else:
            form.fields[field].queryset=model.objects.filter(business=b,**({'active':True} if key=='staff' else {}))
            form.fields[field].label_from_instance=lambda x:x.name
    part=PartForm(); part.fields['product'].queryset=StockProduct.objects.filter(business=b)
    part.fields['product'].label_from_instance=lambda p:f'{p.name} ({p.quantity} шт.)'
    error=''
    if request.method=='POST' and writable:
        try:
            with transaction.atomic():
                Business.objects.filter(pk=b.pk).update(name=F("name"))
                Business.objects.select_for_update().get(pk=b.pk)
                if action=='add':
                    if not create_allowed: raise ValueError('Подключите клиентов и автомобили.')
                    if form.is_valid():
                        o=form.save(commit=False); o.business=b; o.save(); return redirect('repair_orders')
                else:
                    o=get_object_or_404(RepairOrder.objects.select_for_update(),business=b,pk=request.POST.get('pk'))
                    if action=='pay':
                        f=PaymentForm(request.POST)
                        if not f.is_valid(): raise ValueError('Некорректная оплата.')
                        d=f.cleaned_data
                        if RepairPayment.objects.filter(token=d['token']).exists(): return redirect('repair_orders')
                        if o.status=='cancelled' or d['amount']>o.debt: raise ValueError('Оплата превышает долг или заказ отменён.')
                        RepairPayment.objects.create(order=o,amount=d['amount'],token=d['token'],method=d['method'] or 'unknown')
                    elif action=='edit':
                        if o.status not in ('new','work'): raise ValueError('Заказ закрыт.')
                        old_vehicle=o.vehicle_id
                        edit=OrderForm(request.POST,instance=o)
                        edit.fields['vehicle'].queryset=Vehicle.objects.filter(business=b,client__business=b)
                        for field,key,model in [('staff','staff',Staff),('post','rooms',Room)]:
                            if key not in enabled: edit.fields.pop(field)
                            else: edit.fields[field].queryset=model.objects.filter(business=b,**({'active':True} if key=='staff' else {}))
                        if not edit.is_valid(): raise ValueError('; '.join(e for es in edit.errors.values() for e in es))
                        changed=edit.save(commit=False)
                        if changed.paid and changed.vehicle_id!=old_vehicle: raise ValueError('Нельзя менять автомобиль оплаченного заказа.')
                        if changed.total<changed.paid: raise ValueError('Смета меньше оплаты.')
                        if changed.status=='work' and changed.post_id and room_busy(b,changed.post,timezone.now(),None,repair=changed.pk): raise ValueError('Пост занят или забронирован.')
                        changed.save()
                    elif action=='part':
                        if 'inventory' not in enabled or o.status not in ('new','work'): raise ValueError('Запчасти недоступны.')
                        f=PartForm(request.POST); f.fields['product'].queryset=StockProduct.objects.filter(business=b)
                        if not f.is_valid(): raise ValueError('Проверьте запчасть, количество и цену.')
                        data=f.cleaned_data
                        product=StockProduct.objects.select_for_update().get(pk=data['product'].pk,business=b)
                        existing=o.parts.filter(product=product)
                        required=sum(p.quantity for p in existing)+data['quantity']
                        if required>product.quantity: raise ValueError(f'Недостаточно на складе: {product.name}. Доступно {product.quantity}, требуется {required}.')
                        price=data['price'] if data['price'] is not None else product.retail_price
                        RepairPart.objects.create(order=o,product=product,quantity=data['quantity'],price=price)
                    elif action=='remove_part':
                        if o.status not in ('new','work'): raise ValueError('Заказ закрыт.')
                        p=get_object_or_404(o.parts,pk=request.POST.get('part'))
                        if o.paid>o.total-p.quantity*p.price: raise ValueError('Нельзя уменьшить смету ниже оплаты.')
                        p.delete()
                    elif action=='start':
                        if o.status!='new': raise ValueError('Заказ уже начат.')
                        if o.post_id:
                            if room_busy(b,o.post,timezone.now(),None,repair=o.pk): raise ValueError('Пост занят или забронирован.')
                        o.status='work'; o.save(update_fields=['status'])
                    elif action=='finish':
                        if o.status!='work': raise ValueError('Сначала начните работы.')
                        if o.parts.exists() and 'inventory' not in enabled: raise ValueError('Подключите склад для списания запчастей.')
                        for p in o.parts.select_related('product').order_by('product_id','pk'):
                            product=StockProduct.objects.select_for_update().get(pk=p.product_id,business=b)
                            if not StockProduct.objects.filter(pk=product.pk,quantity__gte=p.quantity).update(quantity=F('quantity')-p.quantity): raise ValueError(f'Недостаточно: {product.name}')
                            p.unit_cost=product.cost; p.save(update_fields=['unit_cost']); StockMovement.objects.create(product=product,delta=-p.quantity,repair_part=p)
                        o.status='done'; o.completed_on=timezone.localdate(); o.save(update_fields=['status','completed_on'])
                    elif action=='cancel':
                        if o.status not in ('new','work') or o.paid: raise ValueError('Нельзя отменить оплаченный или завершённый заказ.')
                        o.status='cancelled'; o.save(update_fields=['status'])
                    else: raise ValueError('Неизвестное действие.')
                    return redirect('repair_orders')
        except ValueError as exc: error=str(exc)
    orders=RepairOrder.objects.filter(business=b).select_related('vehicle__client','staff','post').prefetch_related('parts__product','payments').order_by('-pk')
    status=request.GET.get('status','all')
    if status in ('new','work','done','cancelled'): orders=orders.filter(status=status)
    query=request.GET.get('q','').strip()[:120]
    if query: orders=orders.filter(Q(title__icontains=query)|Q(vehicle__name__icontains=query)|Q(vehicle__plate__icontains=query)|Q(vehicle__client__name__icontains=query))
    for order in orders:
        order.payment_token=uuid.uuid4()
        if order.status in ('new','work'):
            edit=OrderForm(instance=order,auto_id=f"repair_{order.pk}_%s")
            edit.fields['vehicle'].queryset=Vehicle.objects.filter(business=b,client__business=b)
            edit.fields['vehicle'].label_from_instance=lambda v: f'{v.name} {v.plate} — {v.client.name}'
            for field,key,model in [('staff','staff',Staff),('post','rooms',Room)]:
                if key not in enabled: edit.fields.pop(field)
                else: edit.fields[field].queryset=model.objects.filter(business=b,**({'active':True} if key=='staff' else {}))
            order.edit_form=edit
        needed={}
        for item in order.parts.all(): needed[item.product_id]=needed.get(item.product_id,0)+item.quantity
        order.shortages=[f'{item.product.name}: нужно {needed[item.product_id]}, доступно {item.product.quantity}' for item in {p.product_id:p for p in order.parts.all()}.values() if needed[item.product_id]>item.product.quantity] if order.status in ('new','work') else []
        order.parts_cost=sum((p.quantity*(p.unit_cost if order.status=='done' else p.product.cost) for p in order.parts.all()),Decimal(0))
        order.gross_profit=order.total-order.parts_cost
    return render(request,'repair_orders.html',dict(form=form,part=part,orders=orders,error=error,writable=writable,create_allowed=create_allowed,inventory='inventory' in enabled,query=query,status=status))
