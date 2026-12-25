"""Stock document actions for the Slotix assistant; accounting stays in the server."""
import re
from uuid import uuid4
from django.db import transaction
from .stock_documents import SupplierForm,DocumentForm,LineForm,post_document,pay_document,doc_paid
from .constructor import lock
from .ai_requirements import require

READ={'supplier_list','stockdoc_list'}
WRITE={'supplier_create','stockdoc_create','stockdoc_post','stockdoc_pay','stockdoc_cancel'}

def params(a,allowed,required=()):
    if not isinstance(a,dict) or set(a)-set(allowed) or any(k not in a for k in required):
        raise ValueError('Уточните параметры склада и закупок.')

def row(doc,details=True):
    paid=doc_paid(doc)
    result=dict(id=doc.pk,name=doc.title,status=doc.get_status_display(),total=str(doc.total),
                paid=str(paid),debt=str(doc.total-paid) if doc.kind=='purchase' and doc.status=='posted' else '0',
                note=doc.get_kind_display()+(' • '+doc.supplier.name if doc.supplier_id else ''))
    if details:
        result['rows']=[dict(name=l.product.name,quantity=l.quantity,amount=str(l.unit_cost),note=l.get_direction_display()) for l in doc.lines.select_related('product')]
    return result

def lookup(b,pk):
    doc=b.stock_documents.filter(pk=pk).first()
    if not doc: raise ValueError('Складской документ не найден.')
    return doc

def draft_forms(b,a):
    params(a,('kind','title','supplier_id','note','lines'),('kind','title','lines'))
    f=DocumentForm(dict(kind=a['kind'],title=a['title'],supplier=a.get('supplier_id'),note=a.get('note','')))
    f.fields['supplier'].queryset=b.suppliers.filter(archived=False)
    if not f.is_valid(): raise ValueError(f.errors.as_text())
    if a['kind']=='production' and a.get('supplier_id'): raise ValueError('Для производства поставщик не требуется.')
    if not isinstance(a['lines'],list) or not 1<=len(a['lines'])<=100: raise ValueError('Добавьте от 1 до 100 позиций.')
    cleaned=[]; seen=set()
    for data in a['lines']:
        params(data,('product_id','direction','quantity','unit_cost'),('product_id','direction','quantity'))
        line=LineForm(dict(product=data['product_id'],direction=data['direction'],quantity=data['quantity'],unit_cost=data.get('unit_cost')))
        line.fields['product'].queryset=b.stock_products.all()
        if not line.is_valid(): raise ValueError(line.errors.as_text())
        d=line.cleaned_data
        if (d['product'].pk,d['direction']) in seen: raise ValueError('Повторяющиеся позиции.')
        seen.add((d['product'].pk,d['direction']))
        if a['kind']=='purchase' and (d['direction']!='in' or d['unit_cost'] is None): raise ValueError('Закупка: только приход с закупочной ценой.')
        if a['kind']=='production': d['unit_cost']=0
        cleaned.append(d)
    return f,cleaned

def preview(b,action,a):
    require(b,'stockdocs')
    if action=='supplier_create':
        params(a,('name','phone','email','note'),('name',))
        f=SupplierForm(a)
        if not f.is_valid(): raise ValueError(f.errors.as_text())
        return 'Добавить поставщика «'+f.cleaned_data['name']+'».'
    if action=='stockdoc_create':
        f,lines=draft_forms(b,a)
        return 'Создать черновик «'+f.cleaned_data['title']+'». Склад пока не изменится.\n'+'\n'.join(d['product'].name+' — '+str(d['quantity'])+' ед., '+str(d['direction'])+', цена '+str(d['unit_cost']) for d in lines)
    doc=lookup(b,a.get('id'))
    if action=='stockdoc_post':
        return 'Провести документ №'+str(doc.pk)+' «'+doc.title+'». Изменятся остатки и себестоимость, для закупки будет учтён долг поставщику.\n'+'\n'.join(l.product.name+' — '+str(l.quantity)+' ед., '+l.get_direction_display()+', цена '+str(l.unit_cost) for l in doc.lines.select_related('product'))
    if action=='stockdoc_pay':
        return 'Оплатить поставщику '+str(a.get('amount'))+' по документу №'+str(doc.pk)+' «'+doc.title+'», способ: '+str(a.get('method','unknown'))+'.'
    return 'Отменить черновик №'+str(doc.pk)+' «'+doc.title+'».'

@transaction.atomic
def execute(b,action,a):
    require(b,'stockdocs')
    if action=='supplier_list':
        params(a,('search',))
        qs=b.suppliers.filter(archived=False)
        if a.get('search'): qs=qs.filter(name__icontains=str(a['search'])[:120])
        return dict(count=qs.count(),rows=[dict(id=x.pk,name=x.name,phone=x.phone,note=x.email) for x in qs[:50]])
    if action=='stockdoc_list':
        params(a,('id','search','kind','status'))
        qs=b.stock_documents.select_related('supplier').prefetch_related('payments').order_by('-pk')
        if 'id' in a: qs=qs.filter(pk=a['id'])
        if a.get('search'): qs=qs.filter(title__icontains=str(a['search'])[:160])
        if a.get('kind'): qs=qs.filter(kind=a['kind'])
        if a.get('status'): qs=qs.filter(status=a['status'])
        return dict(count=qs.count(),rows=[row(d,details='id' in a) for d in qs[:50]])
    b=lock(b)
    require(b,'stockdocs')
    if action=='supplier_create':
        params(a,('name','phone','email','note'),('name',))
        f=SupplierForm(a)
        if not f.is_valid(): raise ValueError(f.errors.as_text())
        supplier=f.save(commit=False);supplier.business=b;supplier.save()
        return dict(id=supplier.pk,name=supplier.name,phone=supplier.phone,note=supplier.email)
    if action=='stockdoc_create':
        f,lines=draft_forms(b,a)
        doc=f.save(commit=False);doc.business=b;doc.save()
        for d in lines: doc.lines.create(**d)
        return row(doc)
    if action in ('stockdoc_post','stockdoc_cancel','stockdoc_pay'):
        params(a,('id','amount','method') if action=='stockdoc_pay' else ('id',),('id','amount') if action=='stockdoc_pay' else ('id',))
        doc=lookup(b,a['id'])
        if action=='stockdoc_post': doc=post_document(b,doc.pk)
        elif action=='stockdoc_pay': pay_document(b,doc.pk,a['amount'],a.get('method','unknown'),uuid4())
        else:
            if doc.status!='draft': raise ValueError('Отменить можно только черновик.')
            doc.status='cancelled';doc.save(update_fields=['status'])
        return row(doc)
    raise ValueError('Неизвестная складская команда.')

def direct(text):
    s=text.casefold().strip(' .!?')
    if s in ('покажи поставщиков','список поставщиков'): return [{'action':'supplier_list','args':{}}]
    if s in ('покажи закупки','список закупок'): return [{'action':'stockdoc_list','args':{'kind':'purchase'}}]
    if s in ('покажи производственные документы','покажи документы производства'): return [{'action':'stockdoc_list','args':{'kind':'production'}}]
    match=re.fullmatch(r'(проведи|отмени|покажи) складской документ\s*(?:№|id\s*)?(\d+)',s)
    if match:
        return [{'action':{'проведи':'stockdoc_post','отмени':'stockdoc_cancel','покажи':'stockdoc_list'}[match[1]],'args':{'id':int(match[2])}}]
    return None
