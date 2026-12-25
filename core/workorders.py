from .system40 import tune
from django import forms
from django.db.models import Q, F, Sum
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.clickjacking import xframe_options_exempt
from .models import WorkOrder, Client, Staff
from .workspaces import active_business
from .modules import module_rows, core_enabled
from .navigation import selected_keys
from django.utils import timezone
from datetime import date, timedelta
from decimal import Decimal

class OrderForm(forms.ModelForm):
    new_client = forms.CharField(label='Клиент', max_length=120, widget=forms.TextInput(attrs={'autocomplete':'off','placeholder':'Введите имя клиента','aria-autocomplete':'list','aria-controls':'client-suggestions'}))
    class Meta:
        model=WorkOrder
        fields=['client','staff','title','price','paid','day','deadline','status','notes','revisions']
        widgets={'day':forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'),'deadline':forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d')}
    def __init__(self,*args,business,**kwargs):
        super().__init__(*args,**kwargs)
        self.business=business
        for spec in business.module_preferences.get('_order_fields',[]):
            code=spec['code']
            field={'text':lambda:forms.CharField(max_length=300),
                   'money':lambda:forms.DecimalField(max_digits=12,decimal_places=2,min_value=0),
                   'number':lambda:forms.DecimalField(max_digits=14,decimal_places=4),
                   'date':lambda:forms.DateField(widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'))}[spec['kind']]()
            field.label=spec['name']
            field.required=False
            field.initial=self.instance.extra_values.get(code,'')
            self.fields[code]=field
        self.fields['client'].queryset=Client.objects.filter(business=business) if core_enabled(business,'clients') else Client.objects.none()
        self.fields['client'].required=False
        self.fields['staff'].queryset=Staff.objects.filter(business=business).filter(Q(active=True)|Q(pk=self.instance.staff_id))
        if not any(r['key']=='staff' and r['selected'] for r in module_rows(business)):
            self.fields.pop('staff')
        self.fields['client'].widget=forms.HiddenInput()
        if self.instance.pk:
            self.fields['new_client'].initial=self.instance.display_client
        self.order_fields(['new_client','client','staff','title','price','paid','day','deadline','status','notes','revisions'])
        prefs=(business.module_preferences or {}).get('_features',{})
        for field,code in [('deadline','deadline'),('notes','notes'),('paid','payment'),('revisions','revisions')]:
            if not prefs.get('workorders.'+code,code!='revisions'):
                self.fields.pop(field)
        tune(self,business,'workorders')
        from .adaptive import contact,mode
        self.directory=mode(business)=='base'
        if not contact(business,'workorders'):
            self.fields.pop('new_client',None)
            self.fields.pop('client',None)
        else:
            if not self.directory:self.fields.pop('client',None)
            self.fields['new_client'].required=business.module_preferences.get('_layouts',{}).get('workorders',{}).get('fields',{}).get('new_client',{}).get('required',self.directory)
    def clean(self):
        d=super().clean()
        if d.get('client') and d['client'].name.strip().casefold() != d.get('new_client','').strip().casefold():
            d['client']=None
        if d.get('price') is not None and d.get('paid',self.instance.paid) > d['price']:
            raise forms.ValidationError('Оплата не может превышать стоимость.')
        if d.get('deadline') and d.get('day') and d['deadline'] < d['day']:
            raise forms.ValidationError('Срок не может быть раньше даты заказа.')
        return d

@login_required(login_url='/')
@xframe_options_exempt
def workorders(request,pk=None):
    b=active_business(request)
    if not b or not any(r['key']=='workorders' and r['selected'] for r in module_rows(b)):
        return redirect('/')
    qs=WorkOrder.objects.filter(business=b).select_related('client','business')
    obj=get_object_or_404(qs,pk=pk) if pk else None
    form=OrderForm(request.POST or None,business=b,instance=obj)
    if request.method=='POST' and form.is_valid():
        if not b.access_active:
            return redirect('subscription')
        with transaction.atomic():
            order=form.save(commit=False);order.business=b
            for spec in b.module_preferences.get('_order_fields',[]):
                code=spec['code']
                if code in request.POST:
                    value=form.cleaned_data.get(code)
                    order.extra_values[code]='' if value is None else str(value)
            if 'new_client' in form.fields:
                name=form.cleaned_data['new_client'].strip()
                client=form.cleaned_data.get('client')
                if name and not client and core_enabled(b,'clients'):
                    # Serialize creation for this business where row locking is supported.
                    type(b).objects.select_for_update().get(pk=b.pk)
                    client=next((c for c in Client.objects.filter(business=b).order_by('pk') if c.name.strip().casefold()==name.casefold()),None)
                    if client is None:
                        client=Client.objects.create(business=b,name=name)
                if not core_enabled(b,'clients') and obj and obj.client_id and obj.display_client.casefold()==name.casefold(): client=obj.client
                order.client=client
                order.client_name=client.name if client else name
            if order.status == 'done':
                order.completed_on=order.completed_on or timezone.localdate()
            else:
                order.completed_on=None
            from .order_payments import save_order
            save_order(order)
        from django.contrib import messages
        messages.success(request,'Заказ сохранён.' if obj else 'Заказ создан.')
        return redirect('workorders')
    status=request.GET.get('status','all')
    payment=request.GET.get('payment','all')
    query=request.GET.get('q','').strip()[:120]
    if status not in ('all','active','done','cancelled'): status='all'
    if 'paid' not in form.fields:payment='all'
    if payment not in ('all','paid','partial','unpaid'): payment='all'
    if status=='active': qs=qs.exclude(status__in=['done','cancelled'])
    elif status!='all': qs=qs.filter(status=status)
    if payment=='paid': qs=qs.filter(paid__gte=F('price'))
    elif payment=='partial': qs=qs.filter(paid__gt=0,paid__lt=F('price'))
    elif payment=='unpaid': qs=qs.filter(paid=0,price__gt=0)
    if query:
        from .text_search import matches
        fields=['pk','title']
        if 'new_client' in form.fields: fields+=['client__name','client_name']
        qs=qs.filter(pk__in=matches(qs.values_list(*fields).iterator(),query))
    active=qs.exclude(status='cancelled')
    totals=active.aggregate(paid_total=Sum('paid'),debt_total=Sum(F('price')-F('paid')))
    from .list_pages import paginate
    page,pager=paginate(request,qs.order_by('-day','-pk'))
    delivery=next((s for s in b.custom_sections.filter(template_key='preset:delivery',archived=False) if b.module_preferences.get(s.nav_key,True)),None)
    return render(request,'workorders.html',{'delivery':delivery,'form':form,'orders':page,'order_pager':pager,'open_new':request.GET.get('new')=='1','editing':obj,'status_filter':status,'payment_filter':payment,'order_query':query,'paid_total':(totals['paid_total'] or Decimal(0)).quantize(Decimal('.01')),'debt_total':(totals['debt_total'] or Decimal(0)).quantize(Decimal('.01'))})

@login_required(login_url='/')
@xframe_options_exempt
def completed_work(request):
    b=active_business(request)
    if not b or not (b.module_preferences or {}).get('completed_work',False):
        return redirect('/')
    today=timezone.localdate()
    period=request.GET.get('period','month')
    start=today if period=='today' else today-timedelta(days=6) if period=='week' else today.replace(day=1)
    end=today
    error=''
    if period=='custom':
        try:
            start=date.fromisoformat(request.GET.get('start','')); end=date.fromisoformat(request.GET.get('end',''))
            if not 0 <= (end-start).days <=365: raise ValueError
        except ValueError:
            start=today.replace(day=1); end=today; error='Некорректный период'
    from django.db.models import Q
    qs=WorkOrder.objects.filter(business=b,status='done').filter(Q(completed_on__range=(start,end))|Q(completed_on__isnull=True,day__range=(start,end))).select_related('client','business').order_by('-completed_on','-day','-pk')
    from .list_pages import paginate
    orders,pager=paginate(request,qs)
    totals=qs.aggregate(total_value=Sum('price'),paid_value=Sum('paid'))
    total=(totals['total_value'] or Decimal(0)).quantize(Decimal('.01'))
    paid=(totals['paid_value'] or Decimal(0)).quantize(Decimal('.01'))
    from .adaptive import contact
    return render(request,'completed_work.html',{'show_contact':contact(b,'workorders'),'orders':orders,'order_pager':pager,'period':period,'start':start,'end':end,'error':error,'total':total,'paid':paid,'debt':total-paid})
