from decimal import Decimal
from uuid import UUID,uuid4
from datetime import date
from django.contrib.auth.decorators import login_required
from django.db import transaction, IntegrityError
from django.core.exceptions import ValidationError
from django.shortcuts import render,redirect,get_object_or_404
from django.http import Http404
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from . import models as m
from .operations import ACTIONS,fields,perform,record_for,lock
from .workspaces import active_business
from .constructor_views import filtered_rows,section_or_404

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def hub(request,rid=None):
    b=active_business(request)
    if not b or not b.setup_completed: return redirect('/')
    if not rid and not (b.module_preferences or {}).get('outlets'): return redirect('module_settings')
    try: r=record_for(b,rid) if rid else None
    except ValueError: raise Http404
    actions=list(ACTIONS)[3:] if r else list(ACTIONS)[:3]
    if r and r.section.template_key!='preset:time': actions.remove('hours')
    error=''
    a=request.POST.get('action')
    if request.method=='POST':
        try:
            if a not in actions: raise ValueError('Выберите действие.')
            perform(b,a,request.POST,UUID(request.POST.get('token','')),rid)
            return redirect(request.path)
        except (ValueError,ValidationError,IntegrityError,OverflowError) as exc:
            from .ai_requirements import ModuleRequired
            if isinstance(exc,ModuleRequired):
                from .ai_configuration import catalog
                error='Включите в настройках CRM — '+', '.join(catalog(b)[k]['label'] for k in exc.keys)
            else: error='Повторная операция или занятое название.' if isinstance(exc,IntegrityError) else str(exc)
    ops=m.Operation.objects.filter(business=b).select_related('order','receipt')
    initial={}
    if r:
        ops=ops.filter(record=r)
        from .constructor import display_value
        defs=list(r.section.fields.filter(archived=False))
        for code in ('total','amount','budget','cost','fee','price'):
            f=next((f for f in defs if f.code==code and f.kind in ('money','formula','number')),None)
            if f:
                initial['amount']=display_value(f,r,defs);break
        initial.update(route=r.values.get('address',''),staff=r.values.get('staff'),day=r.due or timezone.localdate(),note=r.title)
    else: ops=ops.filter(record=None)
    forms=[(k,ACTIONS[k][0],fields(b,k,request.POST if k==a else None,initial),str(uuid4()),k==a) for k in actions]
    extra=[]
    if r:
        focus={'time':'hours','delivery':'route cost','assets':'asset','recurring':'cycle stop',
               'support':'message deadline','documents':'paper','leads':'order deadline message',
               'estimate':'order paper','jobs':'order deadline'}.get(r.section.template_key.split(':')[-1],'order message deadline')
        extra=[row for row in forms if row[0] not in focus.split() and not row[-1]]
        forms=[row for row in forms if row not in extra]
    today=timezone.localdate()
    history=list(ops[:250])
    for item in history:
        if item.action=='asset':
            start=date.fromisoformat(item.data['day'])
            life=int(item.data['life'])
            elapsed=max(0,min(life,12*(today.year-start.year)+today.month-start.month-(today.day<start.day)))
            item.residual=(Decimal(item.data['amount'])*(life-elapsed)/life).quantize(Decimal('.01'))
    locations=m.Outlet.objects.filter(business=b)
    products=list(b.stock_products.order_by('name')) if not r else []
    for p in products: p.total=p.quantity
    lookup={p.pk:p for p in products}
    bins=list(m.BinBalance.objects.filter(product__business=b,outlet__business=b,quantity__gt=0).select_related('product','outlet')) if not r else []
    for x in bins: lookup[x.product_id].total+=x.quantity
    return render(request,'operations.html',dict(business=b,record=r,actions=forms,extra=extra,history=history,error=error,products=products,bins=bins,outlets=locations,today=today))

@login_required(login_url='/')
@xframe_options_exempt
def paper(request,pk):
    b=active_business(request)
    op=get_object_or_404(m.Operation,business=b,pk=pk,action='paper')
    return render(request,'paper.html',{'op':op})

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def report(request,key):
    b=active_business(request)
    if not b: return redirect('/')
    s=section_or_404(b,key)
    error=''
    if request.method=='POST':
        try:
            with transaction.atomic():
                b=lock(b)
                d=request.POST
                if d.get('disable'):
                    rule=get_object_or_404(m.Workflow,section=s,pk=d['disable'])
                    rule.active=False;rule.save()
                else:
                    status=get_object_or_404(s.statuses,archived=False,pk=d['status']) if d.get('status') else None
                    field=get_object_or_404(s.fields,archived=False,pk=d['field']) if d.get('field') else None
                    tasks=[t.strip() for t in d.get('tasks','').splitlines() if t.strip()]
                    if not 1<=len(tasks)<=10 or any(len(t)>160 for t in tasks): raise ValueError('Укажите до 10 задач по 160 символов.')
                    if d.get('op') not in ('eq','gt','lt','has'): raise ValueError('Выберите условие.')
                    if field and not d.get('value'): raise ValueError('Укажите значение.')
                    price=None
                    if d.get('price'):
                        if not status: raise ValueError('Выберите статус, при котором создаётся заказ.')
                        price=get_object_or_404(s.fields,pk=d['price'],archived=False,kind__in=['number','money','formula'])
                        from .modules import core_enabled
                        if not core_enabled(b,'workorders'): raise ValueError('Включите свободные заказы в настройках.')
                    m.Workflow.objects.create(section=s,status=status,field=field,order_amount=price,comparison=d['op'],value=d.get('value','')[:150],tasks=tasks)
                    from .constructor import place_on_home
                    place_on_home(b,['custom_tasks'])
            return redirect(request.path)
        except ValueError as exc: error=str(exc)
    defs,rows=filtered_rows(b,s,request.GET)
    numbers=[f for f in defs if f.kind in ('number','money','formula')]
    metric=request.GET.get('metric','')
    group=request.GET.get('group','')
    groups={}
    for r,cells in rows:
        label=cells.get(group) if group else (r.status.name if r.status else '')
        value=Decimal(cells.get(metric) or 0) if metric in {x.code for x in numbers} else Decimal(1)
        groups[label or 'Без значения']=groups.get(label or 'Без значения',0)+value
    scale=max([abs(x) for x in groups.values()]+[Decimal('.01')])
    bars=[(label,value,int(100*abs(value)/scale)) for label,value in groups.items()]
    converted=m.Operation.objects.filter(business=b,action='order',record_id__in=[r.pk for r,c in rows]).count()
    return render(request,'op_report.html',dict(business=b,section=s,fields=defs,numbers=numbers,bars=bars,metric=metric,group=group,
        total=len(rows),converted=converted,percent=round(converted*100/max(1,len(rows)),1),error=error,rules=m.Workflow.objects.filter(section=s,active=True)))
