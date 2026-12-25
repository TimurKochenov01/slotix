import uuid
from datetime import timedelta, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from django import forms
from django.db import transaction, IntegrityError
from django.db.models import Sum, F, Q
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from .models import Business, Client, Staff, Room, Booking, GroupSession, RepairOrder, FieldVisit, RentalSession, RentalTariff, VisitRentalPayment, RentalReservation, RentalTimeTariff, VisitMaterial, StockMovement
from .modules import module_rows, core_enabled, feature_enabled
from .workspaces import active_business
from .models import StockProduct, RetailReceipt, RetailPayment
from .retail import create_receipt, change_receipt, earn, methods
from .resource_schedule import staff_busy, room_busy
from .availability import fits_schedule

class VisitForm(forms.ModelForm):
    class Meta:
        model=FieldVisit
        fields=['name','client','staff','address','start','end','price','travel','cost','note']
        labels=dict(name='Услуга',client='Клиент',staff='Сотрудник',address='Адрес',start='Начало',end='Окончание',price='Стоимость услуги',travel='Стоимость выезда',cost='Расходы',note='Комментарий')
        widgets={k:forms.DateTimeInput(attrs={'type':'datetime-local'},format='%Y-%m-%dT%H:%M') for k in ('start','end')}

class RentalForm(forms.ModelForm):
    class Meta:
        model=RentalSession
        fields=['room','client','rate','planned_end']
        labels=dict(room='Помещение',client='Клиент',rate='Базовый тариф ₽/ч',planned_end='Плановое окончание')
        widgets={'planned_end':forms.DateTimeInput(attrs={'type':'datetime-local'})}

class TariffForm(forms.ModelForm):
    class Meta:
        model=RentalTariff
        fields=['room','weekday','rate']
        labels=dict(room='Помещение',weekday='День недели',rate='Тариф ₽/ч')

class PaymentForm(forms.Form):
    amount=forms.DecimalField(min_value=Decimal('.01'),max_digits=12,decimal_places=2)
    token=forms.UUIDField()

class ReservationForm(forms.ModelForm):
    class Meta:
        model=RentalReservation
        fields=['room','client','start','end','rate']
        labels=dict(room='Помещение',client='Клиент',start='Начало брони',end='Конец брони',rate='Базовый тариф ₽/ч')
        widgets={k:forms.DateTimeInput(attrs={'type':'datetime-local'},format='%Y-%m-%dT%H:%M') for k in ('start','end')}

class TimeTariffForm(forms.ModelForm):
    class Meta:
        model=RentalTimeTariff
        fields=['room','weekday','start_time','end_time','rate']
        labels=dict(room='Помещение',weekday='День недели',start_time='С',end_time='До',rate='Тариф ₽/ч')
        widgets={k:forms.TimeInput(attrs={'type':'time'},format='%H:%M') for k in ('start_time','end_time')}
    def clean(self):
        d=super().clean()
        if d.get('start_time') and d.get('end_time') and d['start_time']>=d['end_time']:
            raise forms.ValidationError('Интервал должен находиться внутри одного дня.')
        return d

def tariff_snapshot(room):
    data={str(t.weekday):str(t.rate) for t in RentalTariff.objects.filter(room=room)}
    data['_bands']=[dict(day=t.weekday,start=t.start_time.isoformat(),end=t.end_time.isoformat(),rate=str(t.rate)) for t in RentalTimeTariff.objects.filter(room=room)]
    return data

def rental_amount(obj, end):
    cursor=obj.started; total=Decimal(0)
    snapshot=obj.tariff_snapshot or {}
    while cursor<end:
        local=timezone.localtime(cursor)
        day=local.date()
        midnight=timezone.make_aware(datetime.combine(day+timedelta(days=1),time.min))
        stop=min(end,midnight)
        rate=Decimal(snapshot.get(str(local.weekday()),str(obj.rate)))
        for band in snapshot.get('_bands',[]):
            if band['day']!=local.weekday(): continue
            lo=timezone.make_aware(datetime.combine(day,time.fromisoformat(band['start'])))
            hi=timezone.make_aware(datetime.combine(day,time.fromisoformat(band['end'])))
            if lo<=cursor<hi:
                rate=Decimal(band['rate']); stop=min(stop,hi)
            elif cursor<lo:
                stop=min(stop,lo)
        total+=Decimal(str((stop-cursor).total_seconds()))*rate/3600
        cursor=stop
    return total.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)

def room_free(b,room,start,end,**kwargs):
    if room_busy(b,room,start,end,**kwargs): raise ValueError('Помещение занято или зарезервировано.')

def validate_visit(b,obj):
    if obj.end<=obj.start: raise ValueError('Окончание должно быть позже начала.')
    if obj.staff_id and staff_busy(b,obj.staff,obj.start,obj.end,visit=obj.pk): raise ValueError('Сотрудник занят записью, занятием или выездом.')
    if obj.staff_id and feature_enabled(b,'staff','schedules') and not fits_schedule(obj.staff,obj.start,obj.end): raise ValueError('Время вне рабочего графика.')

def page(request,key):
    b=active_business(request)
    if not b or not b.setup_completed: return redirect('/')
    enabled={r['key'] for r in module_rows(b) if r['ready'] and r['selected']}
    if key not in enabled: return redirect('module_settings')
    visit=key=='visits'; model=FieldVisit if visit else RentalSession
    writable=b.access_active and (visit or 'rooms' in enabled)
    action=request.POST.get('action'); form=(VisitForm if visit else RentalForm)(request.POST if action=='add' else None)
    tariff=TariffForm(request.POST if action=='tariff' else None,auto_id='tariff_%s')
    rooms=Room.objects.filter(business=b)
    tariff.fields['room'].queryset=rooms
    reservation=ReservationForm(request.POST if action=='reserve' else None,auto_id='reserve_%s')
    reservation.fields['room'].queryset=rooms
    reservation.fields['client'].queryset=Client.objects.filter(business=b)
    if not core_enabled(b,'clients'): reservation.fields.pop('client')
    band=TimeTariffForm(request.POST if action=='band' else None,auto_id='band_%s')
    band.fields['room'].queryset=rooms
    if 'room' in form.fields: form.fields['room'].queryset=rooms
    if not core_enabled(b,'clients'): form.fields.pop('client',None)
    else: form.fields['client'].queryset=Client.objects.filter(business=b)
    if visit:
        if 'staff' not in enabled: form.fields.pop('staff',None)
        else: form.fields['staff'].queryset=Staff.objects.filter(business=b,active=True)
        if not feature_enabled(b,key,'travel'): form.fields.pop('travel',None)
    tariffs=not visit and feature_enabled(b,key,'weekend')
    extend=not visit and feature_enabled(b,key,'extend')
    reservations_enabled=not visit and feature_enabled(b,key,'reservations')
    materials_enabled=visit and 'inventory' in enabled
    material_add=materials_enabled and feature_enabled(b,key,'materials')
    goods_enabled=not visit and 'sales' in enabled and 'inventory' in enabled
    error=''
    if request.method=='POST' and writable:
        try:
            with transaction.atomic():
                Business.objects.filter(pk=b.pk).update(name=F("name"))
                Business.objects.select_for_update().get(pk=b.pk)
                if action=='add' and form.is_valid():
                    obj=form.save(commit=False); obj.business=b
                    if visit:
                        validate_visit(b,obj)
                    else:
                        obj.started=timezone.now()
                        if obj.planned_end and obj.planned_end<=obj.started: raise ValueError('Укажите будущее окончание.')
                        if RentalSession.objects.filter(business=b,room=obj.room,ended__isnull=True).exists(): raise ValueError('Помещение уже занято.')
                        room_free(b,obj.room,obj.started,obj.planned_end)
                        if tariffs: obj.tariff_snapshot=tariff_snapshot(obj.room)
                    obj.save(); return redirect(key if visit else 'rentals')
                if action=='reserve' and reservations_enabled and reservation.is_valid():
                    obj=reservation.save(commit=False); obj.business=b
                    if obj.start<timezone.now() or obj.end<=obj.start: raise ValueError('Укажите будущий интервал бронирования.')
                    room_free(b,obj.room,obj.start,obj.end)
                    obj.save(); return redirect('rentals')
                if not visit and action in ('reservation_start','reservation_cancel'):
                    hold=get_object_or_404(RentalReservation.objects.select_for_update(),business=b,pk=request.POST.get('pk'))
                    if hold.status!='planned': raise ValueError('Бронь уже закрыта.')
                    if action=='reservation_cancel':
                        hold.status='cancelled'; hold.save(update_fields=['status'])
                    else:
                        now=timezone.now()
                        if now<hold.start or now>=hold.end: raise ValueError('Начать бронь можно только в пределах её времени.')
                        if RentalSession.objects.filter(business=b,room=hold.room,ended__isnull=True).exists(): raise ValueError('Помещение ещё занято.')
                        room_free(b,hold.room,now,hold.end,reservation=hold.pk)
                        hold.session=RentalSession.objects.create(business=b,room=hold.room,client=hold.client,rate=hold.rate,started=now,planned_end=hold.end,tariff_snapshot=tariff_snapshot(hold.room) if tariffs else {})
                        hold.status='started'; hold.save(update_fields=['session','status'])
                    return redirect('rentals')
                if tariffs and action=='band' and band.is_valid():
                    d=band.cleaned_data
                    qs=RentalTimeTariff.objects.filter(room=d['room'],weekday=d['weekday'])
                    exact=qs.filter(start_time=d['start_time'],end_time=d['end_time']).first()
                    if qs.filter(start_time__lt=d['end_time'],end_time__gt=d['start_time']).exclude(pk=exact.pk if exact else None).exists(): raise ValueError('Тарифные интервалы пересекаются.')
                    RentalTimeTariff.objects.update_or_create(room=d['room'],weekday=d['weekday'],start_time=d['start_time'],end_time=d['end_time'],defaults={'rate':d['rate']})
                    return redirect('rentals')
                if tariffs and action=='band_delete':
                    get_object_or_404(RentalTimeTariff,room__business=b,pk=request.POST.get('pk')).delete()
                    return redirect('rentals')
                if action=='tariff_delete' and tariffs:
                    get_object_or_404(RentalTariff,room__business=b,pk=request.POST.get('pk')).delete()
                    return redirect('rentals')
                if action=='tariff' and tariffs and tariff.is_valid():
                    d=tariff.cleaned_data; RentalTariff.objects.update_or_create(room=d['room'],weekday=d['weekday'],defaults={'rate':d['rate']}); return redirect('rentals')
                if action in ('done','cancel','stop','extend','pay','goods','goods_return','edit','material','remove_material'):
                    obj=get_object_or_404(model.objects.select_for_update(),business=b,pk=request.POST.get('pk'))
                    paid=obj.payments.aggregate(v=Sum('amount'))['v'] or Decimal(0)
                    if action=='edit' and visit and obj.status=='planned':
                        edit=VisitForm(request.POST,instance=obj)
                        if not core_enabled(b,'clients'): edit.fields.pop('client')
                        else: edit.fields['client'].queryset=Client.objects.filter(business=b)
                        if 'staff' not in enabled: edit.fields.pop('staff')
                        else: edit.fields['staff'].queryset=Staff.objects.filter(business=b,active=True)
                        if not feature_enabled(b,key,'travel'): edit.fields.pop('travel')
                        if not edit.is_valid(): raise ValueError('; '.join(e for es in edit.errors.values() for e in es))
                        old_client_id=obj.client_id
                        changed=edit.save(commit=False)
                        if changed.total<paid: raise ValueError('Стоимость меньше уже полученной оплаты.')
                        if paid and changed.client_id!=old_client_id: raise ValueError('Нельзя заменить клиента после оплаты.')
                        validate_visit(b,changed); changed.save()
                    elif action=='material' and material_add and obj.status=='planned':
                        product=get_object_or_404(StockProduct.objects.select_for_update(),business=b,pk=request.POST.get('product'))
                        qty=forms.IntegerField(min_value=1,max_value=1000000).clean(request.POST.get('quantity'))
                        line=obj.materials.filter(product=product).first()
                        quantity=qty+(line.quantity if line else 0)
                        if quantity>product.quantity: raise ValueError('Недостаточно материала на складе.')
                        obj.materials.update_or_create(product=product,defaults={'quantity':quantity})
                    elif action=='remove_material' and materials_enabled and obj.status=='planned':
                        get_object_or_404(obj.materials,pk=request.POST.get('material')).delete()
                    elif action=='goods' and goods_enabled and not obj.ended:
                        key=str(uuid.UUID(request.POST.get('token','')))
                        product=get_object_or_404(StockProduct,business=b,pk=request.POST.get('product'))
                        qty=forms.IntegerField(min_value=1,max_value=1000000).clean(request.POST.get('quantity'))
                        create_receipt(b,[(product.pk,qty,product.retail_price)],obj.client,Decimal(0),'cash',key,rental=obj)
                    elif action=='goods_return' and not visit and feature_enabled(b,'sales','returns'):
                        change_receipt(b,request.POST.get('receipt'),'return',Decimal(0),'cash',str(uuid.UUID(request.POST.get('token',''))),rental=obj)
                    elif action=='done' and visit and obj.status=='planned':
                        if obj.start>timezone.now(): raise ValueError('Выезд ещё не начался.')
                        if obj.materials.exists() and not materials_enabled: raise ValueError('Включите склад для списания материалов.')
                        for line in obj.materials.select_related('product').order_by('product_id'):
                            product=StockProduct.objects.select_for_update().get(business=b,pk=line.product_id)
                            if not StockProduct.objects.filter(pk=product.pk,quantity__gte=line.quantity).update(quantity=F('quantity')-line.quantity): raise ValueError('Недостаточно материала: '+product.name)
                            line.unit_cost=product.cost; line.save(update_fields=['unit_cost'])
                            StockMovement.objects.create(product=product,delta=-line.quantity,visit_material=line)
                        obj.status='done'; obj.completed_at=timezone.now(); obj.save(update_fields=['status','completed_at'])
                    elif action=='cancel' and visit and obj.status=='planned' and not paid:
                        obj.status='cancelled'; obj.save(update_fields=['status'])
                    elif action=='stop' and not visit and not obj.ended:
                        obj.ended=timezone.now(); obj.amount=rental_amount(obj,obj.ended); obj.save(update_fields=['ended','amount'])
                    elif action=='extend' and extend and not obj.ended:
                        minutes=forms.IntegerField(min_value=1,max_value=1440).clean(request.POST.get('minutes'))
                        end=max(obj.planned_end or timezone.now(),timezone.now())+timedelta(minutes=minutes)
                        room_free(b,obj.room,timezone.now(),end,rental=obj.pk); obj.planned_end=end; obj.save(update_fields=['planned_end'])
                    elif action=='pay':
                        pf=PaymentForm(request.POST)
                        if not pf.is_valid(): raise ValueError('Некорректная сумма платежа.')
                        d=pf.cleaned_data
                        if VisitRentalPayment.objects.filter(token=d['token']).exists() or RetailPayment.objects.filter(token=str(d['token'])).exists(): return redirect('visits' if visit else 'rentals')
                        if (visit and obj.status=='cancelled') or (not visit and not obj.ended): raise ValueError('Оплата недоступна.')
                        receipts=[] if visit else list(obj.retail_receipts.select_for_update().filter(returned_on__isnull=True).order_by('pk'))
                        base_debt=max(Decimal(0),(obj.total if visit else obj.amount)-paid)
                        if d['amount']>base_debt+sum((r.debt for r in receipts),Decimal(0)): raise ValueError('Сумма превышает задолженность.')
                        method=request.POST.get('method','cash')
                        if method not in methods: raise ValueError('Неверный способ оплаты.')
                        base_payment=min(base_debt,d['amount'])
                        if base_payment:
                            VisitRentalPayment.objects.create(visit=obj if visit else None,rental=None if visit else obj,amount=base_payment,token=d['token'],method=method)
                        remaining=d['amount']-base_payment
                        for r in receipts:
                            part=min(remaining,r.debt)
                            if part:
                                payment_key=str(d['token']) if not base_payment and remaining==d['amount'] else str(uuid.uuid5(d['token'],str(r.pk)))
                                RetailPayment.objects.create(receipt=r,amount=part,method=method,token=payment_key)
                                earn(r,b)
                                remaining-=part
                    else: raise ValueError('Операция недоступна.')
                    return redirect('visits' if visit else 'rentals')
        except (ValueError,forms.ValidationError,IntegrityError,StockProduct.DoesNotExist) as e: error=str(e)
    items=model.objects.filter(business=b).order_by('-pk').prefetch_related('payments')
    query=request.GET.get('q','').strip()[:120]
    if query:
        find=(Q(name__icontains=query)|Q(address__icontains=query)) if visit else Q(room__name__icontains=query)
        if core_enabled(b,'clients'):find|=Q(client__name__icontains=query)
        items=items.filter(find)
    state=request.GET.get('status','all')
    if visit and state in ('planned','done','cancelled'): items=items.filter(status=state)
    elif not visit and state in ('planned','done'): items=items.filter(ended__isnull=state=='planned')
    for obj in items:
        if visit:
            obj.material_cost=sum((r.quantity*(r.unit_cost if obj.status=='done' else r.product.cost) for r in obj.materials.select_related('product')),Decimal(0))
            if obj.status=='planned':
                edit=VisitForm(instance=obj,auto_id=f"visit_{obj.pk}_%s")
                if not core_enabled(b,'clients'): edit.fields.pop('client')
                else: edit.fields['client'].queryset=Client.objects.filter(business=b)
                if 'staff' not in enabled: edit.fields.pop('staff')
                else: edit.fields['staff'].queryset=Staff.objects.filter(business=b,active=True)
                if not feature_enabled(b,key,'travel'): edit.fields.pop('travel')
                obj.edit_form=edit
        obj.paid=sum((p.amount for p in obj.payments.all()),Decimal(0))
        obj.goods=[] if visit else list(obj.retail_receipts.prefetch_related('lines__product','payments').order_by('pk'))
        active_goods=[r for r in obj.goods if not r.returned_on]
        obj.goods_total=sum((r.total for r in active_goods),Decimal(0))
        obj.paid+=sum((r.paid for r in active_goods),Decimal(0))
        obj.bill=(obj.total if visit else obj.amount if obj.ended else rental_amount(obj,timezone.now()))+obj.goods_total
        obj.debt=Decimal(0) if visit and obj.status=='cancelled' else obj.bill-obj.paid; obj.token=uuid.uuid4()
    return render(request,'visits_rental.html',dict(reservations_enabled=reservations_enabled,material_add=material_add,reservation=reservation, reservations=RentalReservation.objects.filter(business=b).select_related('room','client').order_by('-start') if not visit else [], band=band, bands=RentalTimeTariff.objects.filter(room__business=b).select_related('room'), materials_enabled=materials_enabled, material_products=StockProduct.objects.filter(business=b,quantity__gt=0).order_by('name') if materials_enabled else [],query=query,state=state,goods_enabled=goods_enabled, goods_returns=not visit and feature_enabled(b,"sales","returns"), products=StockProduct.objects.filter(business=b,quantity__gt=0).order_by("name") if goods_enabled else [],visit=visit,form=form,tariff=tariff,tariffs=tariffs,tariff_items=RentalTariff.objects.filter(room__business=b),extend=extend,items=items,writable=writable,error=error,business=b))

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def visits(request): return page(request,'visits')

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def rentals(request): return page(request,'hourly')
