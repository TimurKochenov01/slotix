from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4
from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction,IntegrityError
from django.db.models import Q
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from . import models as m
from .constructor import lock
from .modules import module_rows
from .workspaces import active_business

ZERO=Decimal(0)
CENT=Decimal('.01')
MAX_COST=Decimal('99999999.99')
MAX_QTY=2147483647

class SupplierForm(forms.ModelForm):
    class Meta:
        model=m.Supplier
        fields=['name','phone','email','note']
        labels=dict(name='Название',phone='Телефон',email='Эл. почта',note='Комментарий')

class DocumentForm(forms.ModelForm):
    class Meta:
        model=m.StockDocument
        fields=['kind','title','supplier','note']
        labels=dict(kind='Тип',title='Назначение',supplier='Поставщик',note='Комментарий')

class LineForm(forms.Form):
    direction=forms.ChoiceField(label='Движение',choices=m.StockDocumentLine._meta.get_field('direction').choices)
    product=forms.ModelChoiceField(label='Товар / материал',queryset=m.StockProduct.objects.none())
    quantity=forms.IntegerField(label='Количество',min_value=1,max_value=1000000)
    unit_cost=forms.DecimalField(label='Цена за единицу (только закупка)',min_value=0,max_digits=10,decimal_places=2,required=False)


def doc_paid(doc):
    return sum((p.amount for p in doc.payments.all()),ZERO)


@transaction.atomic
def post_document(b,pk):
    b=lock(b)
    if not all(any(r['selected'] and r['key']==key for r in module_rows(b)) for key in ('stockdocs','inventory')): raise ValueError('Подключите закупки и склад.')
    doc=m.StockDocument.objects.select_for_update().filter(business=b,pk=pk).first()
    if not doc or doc.status!='draft': raise ValueError('Документ уже закрыт или не найден.')
    lines=list(doc.lines.select_related('product').order_by('pk'))
    if not lines or len(lines)>100: raise ValueError('Добавьте от 1 до 100 позиций.')
    products={p.pk:p for p in m.StockProduct.objects.select_for_update().filter(business=b,pk__in={l.product_id for l in lines}).order_by('pk')}
    if len(products)!=len({l.product_id for l in lines}): raise ValueError('Неверный товар.')
    incoming=[l for l in lines if l.direction=='in']
    outgoing=[l for l in lines if l.direction=='out']
    if doc.kind=='purchase':
        if not incoming or outgoing: raise ValueError('Закупка состоит только из приходных позиций.')
        total=sum((l.unit_cost*l.quantity for l in incoming),ZERO)
    elif doc.kind=='production':
        if not outgoing or len(incoming)!=1: raise ValueError('Для производства нужен один готовый товар и хотя бы один материал.')
        if incoming[0].product_id in {l.product_id for l in outgoing}: raise ValueError('Готовый товар не может быть собственным материалом.')
        for line in outgoing: line.unit_cost=products[line.product_id].cost
        total=sum((l.unit_cost*l.quantity for l in outgoing),ZERO)
        incoming[0].unit_cost=(total/incoming[0].quantity).quantize(CENT,rounding=ROUND_HALF_UP)
        if incoming[0].unit_cost>MAX_COST: raise ValueError('Себестоимость готовой единицы слишком велика.')
    else: raise ValueError('Неизвестный тип документа.')
    if total>Decimal('999999999999.99'): raise ValueError('Сумма документа превышает допустимую.')
    for line in outgoing:
        p=products[line.product_id]
        if p.quantity<line.quantity: raise ValueError('Не хватает материала: '+p.name)
        p.quantity-=line.quantity;p.save(update_fields=['quantity'])
        line.save(update_fields=['unit_cost'])
        m.StockMovement.objects.create(product=p,delta=-line.quantity,document_line=line)
    for line in incoming:
        p=products[line.product_id]
        new_qty=p.quantity+line.quantity
        if new_qty>MAX_QTY: raise ValueError('Слишком большой складской остаток.')
        # Weighted average preserves prior stock value (to currency precision).
        p.cost=((p.quantity*p.cost+line.quantity*line.unit_cost)/new_qty).quantize(CENT,rounding=ROUND_HALF_UP)
        p.quantity=new_qty;p.save(update_fields=['cost','quantity'])
        line.save(update_fields=['unit_cost'])
        m.StockMovement.objects.create(product=p,delta=line.quantity,document_line=line)
    doc.status='posted';doc.total=total;doc.posted_on=timezone.localdate();doc.save(update_fields=['status','total','posted_on'])
    return doc


@transaction.atomic
def pay_document(b,pk,amount,method,token):
    b=lock(b)
    if not any(r['key']=='stockdocs' and r['selected'] for r in module_rows(b)):
        raise ValueError('Подключите закупки и производство.')
    doc=b.stock_documents.select_for_update().filter(pk=pk).first()
    if not doc or doc.kind!='purchase' or doc.status!='posted':
        raise ValueError('Сначала проведите закупку.')
    token=forms.UUIDField().clean(token)
    existing=m.StockDocumentPayment.objects.filter(token=token,document=doc).first()
    if existing: return existing
    amount=forms.DecimalField(min_value=CENT,max_digits=14,decimal_places=2).clean(amount)
    method=forms.ChoiceField(choices=m.PAYMENT_METHODS).clean(method)
    if amount>doc.total-doc_paid(doc): raise ValueError('Оплата превышает задолженность поставщику.')
    return m.StockDocumentPayment.objects.create(document=doc,amount=amount,method=method,token=token)


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def stock_documents(request):
    b=active_business(request)
    if not b or not b.setup_completed: return redirect('/')
    enabled={r['key'] for r in module_rows(b) if r['selected']}
    if 'stockdocs' not in enabled: return redirect('module_settings')
    action=request.POST.get('action')
    writable=b.access_active
    supplier_form=SupplierForm(request.POST if action=='supplier_add' else None,auto_id='supplier_%s')
    doc_form=DocumentForm(request.POST if action=='create' else None,auto_id='document_%s')
    doc_form.fields['supplier'].queryset=b.suppliers.filter(archived=False)
    line_form=LineForm()
    line_form.fields['product'].queryset=b.stock_products.order_by('name','pk')
    error=''
    if request.method=='POST' and writable:
        try:
            with transaction.atomic():
                b=lock(b)
                if action in ('supplier_add','supplier_edit','supplier_archive','supplier_restore'):
                    obj=get_object_or_404(b.suppliers,pk=request.POST.get('pk')) if action!='supplier_add' else None
                    if action in ('supplier_archive','supplier_restore'):
                        obj.archived=action=='supplier_archive';obj.save(update_fields=['archived'])
                    else:
                        f=SupplierForm(request.POST,instance=obj)
                        if not f.is_valid(): raise ValueError(str(f.errors.as_text()))
                        supplier=f.save(commit=False);supplier.business=b;supplier.save()
                    return redirect('stock_documents')
                if action=='create':
                    if 'inventory' not in enabled: raise ValueError('Подключите склад.')
                    if not doc_form.is_valid(): raise ValueError(str(doc_form.errors.as_text()))
                    doc=doc_form.save(commit=False);doc.business=b
                    if doc.kind=='production': doc.supplier=None
                    doc.save();return redirect('stock_documents')
                doc=get_object_or_404(b.stock_documents.select_for_update(),pk=request.POST.get('pk'))
                if action=='pay':
                    pay_document(b,doc.pk,request.POST.get('amount'),request.POST.get('method'),request.POST.get('token'))
                else:
                    if 'inventory' not in enabled: raise ValueError('Подключите склад.')
                    if doc.status!='draft': raise ValueError('Проведённые или отменённые документы недоступны для редактирования.')
                    if action=='line_add':
                        form=LineForm(request.POST);form.fields['product'].queryset=b.stock_products.all()
                        if not form.is_valid(): raise ValueError(form.errors.as_text())
                        d=form.cleaned_data
                        if doc.kind=='purchase' and d['direction']!='in': raise ValueError('Для закупки выберите приход.')
                        if doc.kind=='purchase' and d['unit_cost'] is None: raise ValueError('Укажите цену закупки.')
                        if doc.lines.count()>=100: raise ValueError('Не более 100 строк.')
                        if doc.lines.filter(product=d['product'],direction=d['direction']).exists(): raise ValueError('Эта позиция уже есть. Удалите её и добавьте с новым количеством.')
                        m.StockDocumentLine.objects.create(document=doc,product=d['product'],direction=d['direction'],quantity=d['quantity'],unit_cost=d['unit_cost'] if doc.kind=='purchase' else ZERO)
                    elif action=='line_remove': get_object_or_404(doc.lines,pk=request.POST.get('line')).delete()
                    elif action=='post': post_document(b,doc.pk)
                    elif action=='cancel': doc.status='cancelled';doc.save(update_fields=['status'])
                    else: raise ValueError('Неизвестное действие.')
                return redirect('stock_documents')
        except (ValueError,forms.ValidationError,IntegrityError) as exc: error=str(exc)
    docs=b.stock_documents.select_related('supplier').prefetch_related('lines__product','payments').order_by('-pk')
    q=request.GET.get('q','').strip()[:120]
    if q: docs=docs.filter(Q(title__icontains=q)|Q(supplier__name__icontains=q))
    status=request.GET.get('status','')
    if status in ('draft','posted','cancelled'): docs=docs.filter(status=status)
    rows=list(docs[:150])
    for doc in rows:
        doc.received=doc_paid(doc);doc.debt=doc.total-doc.received if doc.kind=='purchase' and doc.status=='posted' else ZERO
        doc.token=uuid4()
        if doc.status=='draft':
            doc.line_form=LineForm(auto_id=f'doc_{doc.pk}_%s',initial={'direction':'in'})
            doc.line_form.fields['product'].queryset=b.stock_products.order_by('name','pk')
    return render(request,'stock_documents.html',dict(business=b,writable=writable,inventory='inventory' in enabled,supplier_form=supplier_form,doc_form=doc_form,
        suppliers=b.suppliers.order_by('archived','name'),documents=rows,error=error,q=q,status=status))
