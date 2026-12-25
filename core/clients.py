from .workspaces import active_business
from .system40 import tune
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_POST
from django.db.models import Q, F
from django.utils import timezone
from .models import Business, Client

class ClientForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = ['name', 'phone', 'telegram', 'notes','email','birthday','address','source']
        widgets = {'birthday':forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'),'notes': forms.Textarea(attrs={'rows': 3}), 'phone': forms.TextInput(attrs={'type':'tel'})}

def client_context(request, business):
    qs = Client.objects.filter(business=business) if business else Client.objects.none()
    q = request.GET.get('q', '').strip()[:100]
    now = timezone.localdate()
    mode=request.GET.get('client_filter','all')
    if mode not in ('all','new','debt'): mode='all'
    filtered=qs
    if q:
        from .text_search import matches
        ids=matches(qs.values_list('pk','name','phone','telegram').iterator(),q)
        filtered=qs.filter(pk__in=ids)
    if mode=='new': filtered=filtered.filter(created_at__year=now.year,created_at__month=now.month)
    elif mode=='debt':
        from .client_balances import outstanding_client_ids
        filtered=filtered.filter(pk__in=outstanding_client_ids(business,filtered))
    from .list_pages import paginate
    page,pager=paginate(request,filtered.order_by('name','pk'),'client_page','#clients')
    return {'client_filter':mode,'client_count': qs.count(), 'new_clients': qs.filter(created_at__year=now.year, created_at__month=now.month).count(), 'clients':page,'client_pager':pager,'client_query': q}

@login_required(login_url='/')
@xframe_options_exempt
def edit_client(request, pk=None):
    business = active_business(request)
    if not business: return redirect('/#settings')
    client = get_object_or_404(Client, pk=pk, business=business) if pk is not None else None
    form = ClientForm(request.POST if request.method == 'POST' else None, instance=client)
    tune(form,business,'clients')
    if request.method == 'POST' and form.is_valid():
        if not business.access_active:return redirect('subscription')
        obj = form.save(commit=False)
        obj.business = business
        obj.save()
        return redirect('client_detail', pk=obj.pk)
    return render(request, 'client_form.html', {'form':form, 'client':client})

@login_required(login_url='/')
@xframe_options_exempt
def client_detail(request, pk):
    business=active_business(request)
    client=get_object_or_404(Client,pk=pk,business=business)
    from .client_balances import balances
    from .modules import feature_enabled
    log=business.bookings.filter(client=client).select_related('service','staff').order_by('-start')[:50] if feature_enabled(business,'clients','history') else []
    form=tune(ClientForm(instance=client),business,'clients')
    info=[(f.label,getattr(client,k)) for k,f in form.fields.items() if k in ('email','birthday','address','source') and getattr(client,k)]
    return render(request,'client_detail.html',{'visit_log':log,'more_info':info,'client':client,**balances(business,client)})

@login_required(login_url='/')
@require_POST
def delete_client(request, pk):
    business=active_business(request)
    client = get_object_or_404(Client, pk=pk, business=business)
    if not business.access_active:return redirect('subscription')
    if not client.retailreceipt_set.exists() and not client.retailsale_set.exists() and not client.workorders.exists() and not client.bookings.exists() and not client.groupparticipant_set.exists() and not client.vehicle_set.exists() and not hasattr(client, "loyalty_account") and not client.giftcertificate_set.exists() and not client.loyaltyoperation_set.exists() and not client.fieldvisit_set.exists():
        from django.db.models.deletion import ProtectedError
        try: client.delete()
        except ProtectedError:
            messages.error(request,'Нельзя удалить клиента: есть связанные записи. Данные сохранены.')
        else:
            messages.success(request,'Клиент удалён.')
    else:
        messages.error(request,'Нельзя удалить клиента: есть связанные записи. Данные сохранены.')
    return redirect('/#clients')
