from django.http import JsonResponse
from django.views.decorators.http import require_GET
from django.db.models import Q
from .workspaces import active_business
from .models import Client, Service, Staff, WorkOrder, Expense, StockProduct

@require_GET
def suggestions(request):
    business = active_business(request)
    if not business:
        return JsonResponse({'items': []}, status=403)
    kind = request.GET.get('kind', '')
    query = request.GET.get('q', '').strip().casefold()[:160]
    sources = {'clients': (Client, 'name'), 'services': (Service, 'name'), 'staff': (Staff, 'name'), 'orders': (WorkOrder, 'title'), 'expenses': (Expense, 'title'), 'stock': (StockProduct, 'name')}
    from .modules import core_enabled, module_rows
    if kind in ('clients','services') and not core_enabled(business,kind): return JsonResponse({'items': []})
    mapped = {'staff':'staff','orders':'workorders','stock':'inventory'}
    if kind in mapped and not any(r['key']==mapped[kind] and r['selected'] for r in module_rows(business)): return JsonResponse({'items': []})
    if kind == 'expenses' and not core_enabled(business,'finance'): return JsonResponse({'items': []})
    items = []
    if query and kind in sources:
        model, field = sources[kind]
        fields = [field] + (['phone'] if kind == 'clients' else [])
        seen = set()
        for row in model.objects.filter(business=business).order_by('-pk').values('pk', *fields).iterator():
            value = row[field]
            phone = row.get('phone', '')
            if query not in value.casefold() and query not in phone.casefold():
                continue
            key = row['pk'] if kind == 'clients' else value.casefold()
            if key in seen: continue
            seen.add(key)
            items.append({'id': row['pk'], 'value': value, 'label': value + (' · ' + phone if phone else '')})
            if len(items) == 12: break
    response = JsonResponse({'items': items})
    response['Cache-Control'] = 'no-store'
    return response
