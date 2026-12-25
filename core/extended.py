from django import forms
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from .models import GroupSession, ClientPass, PassAttendance, RentalSession, Business, Room, RetailSale, Vehicle, Room, Project, ProjectTask, StockMovement, StockProduct
from .modules import module_rows, feature_enabled, core_enabled, CATALOG
from .workspaces import active_business

SPECS={'passes':(ClientPass,['client','name','remaining','price','expiry']), 'hourly':(RentalSession,['room','client','rate']), 'sales':(RetailSale,['product','client','quantity','price','day']), 'vehicles':(Vehicle,['client','name','vin','plate','mileage']), 'rooms':(Room,['name','capacity','equipment']), 'projects':(Project,['order','name','deadline','stage'])}
LABELS={'remaining':'Количество посещений','expiry':'Действует до','room':'Помещение','rate':'Цена за час, ₽','product':'Товар','client':'Клиент','quantity':'Количество','price':'Цена за единицу','day':'Дата','name':'Название','vin':'VIN','plate':'Госномер','mileage':'Пробег','capacity':'Вместимость','equipment':'Оборудование','order':'Заказ','deadline':'Срок','stage':'Этап'}
OPTIONAL={'passes':{'expiry':'expiry'},'vehicles':{'vin':'vin','plate':'plate','mileage':'mileage'},'rooms':{'capacity':'capacity','equipment':'equipment'},'projects':{'deadline':'deadlines','stage':'stages'}}
DEPS={'passes':('clients',),'hourly':('rooms',),'sales':('inventory',),'vehicles':('clients',),'projects':('workorders',)}
def enabled(b,k):
    return core_enabled(b,k) if k=='clients' else any(r['key']==k and r['selected'] for r in module_rows(b))

@transaction.atomic
def sell(b, sale):
    p=StockProduct.objects.select_for_update().get(pk=sale.product_id,business=b)
    if not StockProduct.objects.filter(pk=p.pk,quantity__gte=sale.quantity).update(quantity=F('quantity')-sale.quantity):
        raise ValueError('Недостаточный остаток.')
    sale.business=b; sale.unit_cost=p.cost; sale.save()
    StockMovement.objects.create(product=p,delta=-sale.quantity)

@transaction.atomic
def return_sale(b, pk):
    sale=RetailSale.objects.select_for_update().get(pk=pk,business=b)
    if not RetailSale.objects.filter(pk=pk,returned=False).update(returned=True,returned_on=timezone.localdate()): raise ValueError('Возврат уже проведён.')
    StockProduct.objects.filter(pk=sale.product_id).update(quantity=F('quantity')+sale.quantity)
    StockMovement.objects.create(product=sale.product,delta=sale.quantity)

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def extended(request,key):
    if key == "sales":
        from .retail import retail
        return retail(request)
    if key == "hourly": return redirect("rentals")
    b=active_business(request)
    if not b or not b.setup_completed or key not in SPECS or not enabled(b,key): return redirect('module_settings')
    if key=='passes':
        from .pass_management import passes
        return passes(request,b)
    model,fields=SPECS[key]; fields=[f for f in fields if f not in OPTIONAL.get(key,{}) or feature_enabled(b,key,OPTIONAL[key][f])]
    if key in ('sales','hourly') and not core_enabled(b,'clients'): fields.remove('client')
    dependencies=[k for k in DEPS.get(key,()) if not enabled(b,k)]
    if key=='projects' and feature_enabled(b,key,'time'):fields.append('hours')
    Form=forms.modelform_factory(model,fields=fields,labels=LABELS,widgets={f:forms.DateInput(attrs={'type':'date'}) for f in fields if f in ('day','deadline','expiry')})
    form=Form(request.POST if request.method=='POST' and request.POST.get('action')=='add' else None)
    for f,qs in [('client',b.clients.all()),('product',b.stock_products.all()),('order',b.workorders.all()),('room',Room.objects.filter(business=b))]:
        if f in form.fields: form.fields[f].queryset=qs
    error=''
    if request.method=='POST' and b.access_active and not dependencies:
        action=request.POST.get('action')
        try:
            if action=='add' and form.is_valid():
                obj=form.save(commit=False); obj.business=b
                if key=='sales': sell(b,obj)
                elif key=='hourly':
                    with transaction.atomic():
                        Business.objects.select_for_update().get(pk=b.pk)
                        if GroupSession.objects.filter(business=b,room=obj.room,end__gt=timezone.now(),start__lte=timezone.now()).exclude(status='cancelled').exists(): raise ValueError('В помещении проходит занятие.')
                        if RentalSession.objects.filter(room=obj.room,ended__isnull=True).exists(): raise ValueError('Помещение уже занято.')
                        obj.save()
                elif key=='passes':
                    if obj.expiry and obj.expiry < timezone.localdate(): raise ValueError('Срок действия уже истёк.')
                    obj.save()
                else: obj.save()
                return redirect('extended_module',key=key)
            if key=='passes' and action in ('use','freeze'):
                with transaction.atomic():
                    obj=get_object_or_404(ClientPass.objects.select_for_update(),business=b,pk=request.POST.get('pk'))
                    if action=='freeze' and feature_enabled(b,key,'freeze'):
                        obj.frozen=not obj.frozen; obj.save(update_fields=['frozen'])
                    elif action=='use' and feature_enabled(b,key,'attendance'):
                        if obj.frozen or not obj.remaining or (obj.expiry and obj.expiry < timezone.localdate()): raise ValueError('Абонемент недоступен.')
                        if not ClientPass.objects.filter(pk=obj.pk,remaining__gt=0,frozen=False).update(remaining=F('remaining')-1): raise ValueError('Нет посещений.')
                        PassAttendance.objects.create(subscription=obj)
                return redirect('extended_module',key=key)
            if key=='hourly' and action=='stop':
                with transaction.atomic():
                    obj=get_object_or_404(RentalSession.objects.select_for_update(),business=b,pk=request.POST.get('pk'))
                    if obj.ended: raise ValueError('Аренда уже завершена.')
                    obj.ended=timezone.now()
                    obj.amount=(Decimal(str((obj.ended-obj.started).total_seconds()))*obj.rate/3600).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
                    if not RentalSession.objects.filter(pk=obj.pk,ended__isnull=True).update(ended=obj.ended,amount=obj.amount): raise ValueError('Аренда уже завершена.')
                return redirect('extended_module',key=key)
            if key=='sales' and action=='return' and feature_enabled(b,key,'returns'):
                return_sale(b,request.POST.get('pk')); return redirect('extended_module',key=key)
            if key=='projects' and action in ('revision','hours'):
                from django.db.models import F
                p=get_object_or_404(Project,business=b,order__business=b,pk=request.POST.get('pk'))
                if action=='revision' and feature_enabled(b,key,'revisions'):
                    type(p.order).objects.filter(pk=p.order_id).update(revisions=F('revisions')+1)
                if action=='hours' and feature_enabled(b,key,'time'):
                    try:hours=forms.DecimalField(max_digits=8,decimal_places=2,min_value=0).clean(request.POST.get('hours'))
                    except forms.ValidationError:raise ValueError('Проверьте часы.')
                    Project.objects.filter(pk=p.pk).update(hours=hours)
                return redirect('extended_module',key=key)
            if key=='projects' and feature_enabled(b,key,'tasks'):
                if action=='task':
                    p=get_object_or_404(Project,business=b,pk=request.POST.get('pk')); title=request.POST.get('name','').strip()
                    if not title or len(title)>120: raise ValueError('Введите название задачи.')
                    ProjectTask.objects.create(project=p,name=title)
                elif action=='done':
                    ProjectTask.objects.filter(project__business=b,pk=request.POST.get('pk')).update(done=True)
                return redirect('extended_module',key=key)
        except (ValueError,RetailSale.DoesNotExist) as e: error=str(e)
    return render(request,'extended.html',dict(history=feature_enabled(b,key,'history'),project_time=feature_enabled(b,key,'time'),revisions=feature_enabled(b,key,'revisions'),project_debt=feature_enabled(b,key,'debt'),business=b,key=key,title=CATALOG[key][0],form=form,items=model.objects.filter(business=b).order_by('-pk'),error=error,dependencies=dependencies,returns=feature_enabled(b,key,'returns'),tasks=feature_enabled(b,key,'tasks'),freeze=feature_enabled(b,key,'freeze'),attendance=feature_enabled(b,key,'attendance'),timer=feature_enabled(b,key,'timer')))
