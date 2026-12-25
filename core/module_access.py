from django.shortcuts import redirect, render
from django.http import JsonResponse
from .workspaces import active_business
from .modules import core_enabled, module_rows

class ModuleAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        name = request.resolver_match.url_name if request.resolver_match else None
        mapping = {'booking_new':'bookings','booking_edit':'bookings','booking_action':'bookings','available_slots':'bookings','staff_list':'staff','staff_new':'staff','staff_edit':'staff','staff_schedule':'staff','analytics':'finance','expenses':'finance','stock':'inventory','workorders':'workorders','workorder_edit':'workorders','completed_work':'completed_work'}
        path = request.path_info
        # Forms rendered for a workspace cannot silently submit into another CRM
        # after it was switched in a different browser tab.
        if request.method == 'POST' and request.user.is_authenticated and '_origin_workspace' in request.POST:
            origin=request.POST.get('_origin_workspace','')
            current=active_business(request)
            if origin!=str(getattr(current,'pk','')):
                if request.headers.get('X-Slotix-Chat')=='1':
                    return JsonResponse({'error':'Рабочее пространство изменилось. Обновите страницу.'},status=409)
                return render(request,'workspace_changed.html',status=409)
        key = mapping.get(name) or ('clients' if path.startswith('/clients/') else 'services' if path.startswith('/services/') else None)
        if not key or not request.user.is_authenticated: return None
        business = active_business(request)
        if not business or not business.setup_completed: return redirect('/')
        if key in ('clients','services','bookings','finance'): enabled = core_enabled(business,key)
        elif key == 'completed_work': enabled = bool((business.module_preferences or {}).get(key)) and any(r['key']=='workorders' and r['selected'] for r in module_rows(business))
        else: enabled = any(r['key']==key and r['ready'] and r['selected'] for r in module_rows(business))
        if not enabled:
            if name == 'available_slots': return JsonResponse({'slots':[]},status=403)
            return redirect('module_settings')
        return None
