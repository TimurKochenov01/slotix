from .workspaces import active_business
from .system40 import tune
from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_POST
from .models import Business, Service, ServiceMaterial
from .materials import enabled
from django.db import transaction
from django.db.models import F

class ServiceForm(forms.ModelForm):
    class Meta:
        model = Service
        fields = ['name', 'description', 'price', 'duration', 'active','category','deposit']

@login_required(login_url='/')
@xframe_options_exempt
def edit_service(request, pk=None):
    business = active_business(request)
    if not business: return redirect('/#settings')
    service = get_object_or_404(Service, pk=pk, business=business) if pk is not None else None
    form = ServiceForm(request.POST if request.method == 'POST' else None, instance=service)
    tune(form,business,'services')
    materials_on = enabled(business)
    products = list(business.stock_products.order_by('name')) if materials_on else []
    quantities = dict(service.materials.values_list('product_id','quantity')) if service else {}
    if request.method == 'POST' and form.is_valid():
        try:
            if not business.access_active: raise ValueError('Подписка неактивна.')
            values = {p.pk: int(request.POST.get('material_'+str(p.pk), '0') or '0') for p in products}
            if any(q < 0 or q > 1000000 for q in values.values()): raise ValueError('Некорректное количество материала.')
            with transaction.atomic():
                Business.objects.filter(pk=business.pk).update(name=F('name'))
                obj = form.save(commit=False)
                obj.deposit=obj.deposit or 0
                if obj.deposit>obj.price:raise ValueError('Предоплата превышает стоимость услуги.')
                obj.business = business
                obj.save()
                if materials_on:
                    obj.materials.all().delete()
                    ServiceMaterial.objects.bulk_create([ServiceMaterial(service=obj, product_id=k, quantity=q) for k,q in values.items() if q])
            return redirect('/#services')
        except ValueError as exc:
            form.add_error(None, str(exc))
    return render(request, 'service_form.html', {'form': form, 'service': service, 'materials_on': materials_on, 'materials': [(p, quantities.get(p.pk, 0)) for p in products]})

@login_required(login_url='/')
@require_POST
def delete_service(request, pk):
    from django.db.models.deletion import ProtectedError
    business=active_business(request)
    obj = get_object_or_404(Service, pk=pk, business=business)
    if not business.access_active:return redirect('subscription')
    try: obj.delete()
    except ProtectedError:
        obj.active=False
        obj.save(update_fields=['active'])
        messages.success(request,'Услуга отключена, поскольку связана с историей записей.')
    else:messages.success(request,'Услуга удалена.')
    return redirect('/#services')
