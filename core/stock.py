from .system40 import tune
from decimal import Decimal
from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F, Sum, DecimalField, ExpressionWrapper
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from .models import StockProduct, StockMovement
from .modules import module_rows, feature_enabled
from .workspaces import active_business

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET', 'POST'])
def stock(request):
    business = active_business(request)
    if not business or not business.setup_completed or not any(r['key']=='inventory' and r['selected'] for r in module_rows(business)):
        return redirect('module_settings')
    cost = feature_enabled(business, 'inventory', 'cost')
    minimum = feature_enabled(business, 'inventory', 'minimum')
    fields = ['name', 'retail_price', 'cost'] + (['minimum'] if minimum else [])
    fields+=['supplier','unit']
    def prepare(f):
        f.fields['supplier'].queryset=business.suppliers.filter(archived=False)
        return tune(f,business,'inventory')
    ProductForm = forms.modelform_factory(StockProduct, fields=fields, labels={'name':'Название', 'retail_price':'Розничная цена, ₽', 'cost':'Закупочная цена', 'minimum':'Минимальный остаток'})
    form = ProductForm(request.POST if request.POST.get('action')=='add' else None)
    prepare(form)
    error = ''
    if request.method == 'POST' and not business.access_active:return redirect('subscription')
    if request.method == 'POST':
        if request.POST.get('action')=='add' and form.is_valid():
            obj = form.save(commit=False); obj.business = business; obj.save()
            return redirect('stock')
        if request.POST.get('action')=='edit':
            product=get_object_or_404(StockProduct,business=business,pk=request.POST.get('product'))
            update=ProductForm(request.POST,instance=product)
            prepare(update)
            if update.is_valid():
                StockProduct.objects.filter(pk=product.pk).update(**update.cleaned_data)
                return redirect('stock')
            error='Проверьте название и цены.'
        if request.POST.get('action')=='move':
            product = get_object_or_404(StockProduct, business=business, pk=request.POST.get('product'))
            try:
                delta = int(request.POST.get('delta',''))
                if not delta or abs(delta)>1000000: raise ValueError
                with transaction.atomic():
                    if not StockProduct.objects.filter(pk=product.pk, quantity__gte=max(0,-delta), quantity__lte=2147483647-max(0,delta)).update(quantity=F('quantity')+delta):
                        raise ValueError
                    StockMovement.objects.create(product=product, delta=delta)
                return redirect('stock')
            except ValueError:
                error = 'Некорректное количество или недостаточный остаток.'
    mode=request.GET.get('stock_filter','all')
    if mode not in ('all','available','low','empty'): mode='all'
    products=business.stock_products.order_by('name','pk')
    if mode=='available': products=products.filter(quantity__gt=0)
    elif mode=='low': products=products.filter(quantity__gt=0,quantity__lte=F('minimum'))
    elif mode=='empty': products=products.filter(quantity=0)
    search=request.GET.get('q','').strip()[:120]
    if search:
        # SQLite's LIKE is ASCII-case-insensitive only; keep Russian names searchable.
        from .text_search import matches
        ids=matches(products.values_list('pk','name').iterator(),search)
        products=products.filter(pk__in=ids)
    from .list_pages import paginate
    products,pager=paginate(request,products.select_related('supplier'))
    totals=business.stock_products.aggregate(
        total_cost=Sum(ExpressionWrapper(F('quantity')*F('cost'),output_field=DecimalField(max_digits=24,decimal_places=2))),
        value=Sum(ExpressionWrapper(F('quantity')*F('retail_price'),output_field=DecimalField(max_digits=24,decimal_places=2))))

    return render(request,'stock.html',{'business':business,'suppliers':business.suppliers.filter(archived=False),'products':products,'stock_pager':pager,'stock_query':search,'stock_filter':mode,'form':form,'error':error,'cost':True,'stock_cost':(totals['total_cost'] or Decimal(0)).quantize(Decimal('.01')),'stock_value':(totals['value'] or Decimal(0)).quantize(Decimal('.01')),'minimum':minimum,'movements':StockMovement.objects.filter(product__business=business).select_related('product','repair_part__order','visit_material__visit','document_line__document').order_by('-pk')[:50]})
