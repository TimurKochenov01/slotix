from .workspaces import active_business
from .industry import LABELS
import json
import hmac
import hashlib
import time
import uuid
from django.views.decorators.csrf import ensure_csrf_cookie
from urllib.parse import parse_qsl
from django import forms
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.views.decorators.http import require_POST
from django.views.decorators.clickjacking import xframe_options_exempt
from .security import rate_limit
from .models import Business
from .clients import client_context
from .bookings import booking_context

class BusinessForm(forms.ModelForm):

    class Meta:
        model = Business
        fields = ['name', 'description', 'notify_new', 'notify_changes']
        labels = {'name': 'Название бизнеса', 'description': 'Описание', 'color': 'Цвет оформления'}
        widgets = {'color': forms.TextInput(attrs={'type': 'color'})}

@require_POST
def telegram_auth(request):
    limited = rate_limit(request, 'telegram-auth', 30)
    if limited is not None:
        return limited
    try:
        if len(request.body) > 16384:
            raise ValueError()
        payload = json.loads(request.body)
        if not isinstance(payload, dict) or not isinstance(payload.get('initData'), str):
            raise ValueError()
        pairs = parse_qsl(payload['initData'], strict_parsing=True)
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError()
        received = data.pop('hash')
        secret = hmac.new(b'WebAppData', settings.BOT_TOKEN.encode(), hashlib.sha256).digest()
        check = '\n'.join((f'{k}={v}' for k, v in sorted(data.items())))
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not settings.BOT_TOKEN or not hmac.compare_digest(received, expected) or abs(time.time() - int(data['auth_date'])) > 3600:
            raise ValueError()
        profile = json.loads(data['user'])
        uid = int(profile['id'])
        if uid <= 0:
            raise ValueError()
    except (ValueError, KeyError, TypeError, OverflowError):
        return JsonResponse({'error': 'Недействительная авторизация Telegram'}, status=403)
    user, created = User.objects.get_or_create(username=f'tg_{uid}', defaults={'first_name': str(profile.get('first_name', ''))[:150]})
    if created:
        user.set_unusable_password()
        user.save(update_fields=['password'])
    if not user.is_active:
        return JsonResponse({'error': 'Вход недоступен'}, status=403)
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    return JsonResponse({'ok': True})

@xframe_options_exempt
@ensure_csrf_cookie
def home(request):
    if not request.user.is_authenticated:
        return render(request, 'login.html')
    business = active_business(request)
    if business is None and Business.objects.filter(owner=request.user).exists():
        return redirect('workspaces')
    if business is None or not business.business_type or (not business.setup_completed and business.business_type != 'universal'):
        from .onboarding import setup_business
        return setup_business(request, business)
    if not business.setup_completed:
        from .onboarding import configure_business
        return configure_business(request, business)
    form = BusinessForm(request.POST or None, instance=business)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.owner = request.user
        if not business:
            obj.slug = uuid.uuid4().hex[:16]
        obj.save()
        return redirect('/#settings')
    labels = LABELS.get(business.business_type, LABELS['solo'])
    from .navigation import navigation, available, selected_keys, home_keys, home_choices
    from .modules import module_rows, core_enabled
    from .constructor import dashboard_cards
    enabled_modules = [r for r in module_rows(business) if r['selected']]
    from .shell import week
    placed=set(selected_keys(business)) | set(home_keys(business))
    from .modules import feature_enabled
    from .list_pages import paginate
    services=business.services.all()
    service_filter=request.GET.get('service_filter','all')
    if service_filter not in ('all','active','inactive'): service_filter='all'
    if service_filter!='all': services=services.filter(active=service_filter=='active')
    service_page,service_pager=paginate(request,services.order_by('name','pk'),'service_page','#services')
    return render(request, 'home.html', {'categories_on':feature_enabled(business,'services','categories'),'week':week(business) if core_enabled(business,'bookings') else [],'business': business, 'custom_dashboard':dashboard_cards(business), 'form': form, 'service_filter':service_filter, 'filtered_services':service_page,'service_pager':service_pager, 'active_services': business.services.filter(active=True).count() if business else 0, **client_context(request, business), **booking_context(request, business), 'stat_labels': [label for key,label in [('bookings','Записи сегодня'),('clients','Всего клиентов'),('services','Активные услуги'),('finance','Выручка сегодня')] if core_enabled(business,key)], 'finance_enabled': core_enabled(business,'finance'), 'bookings_enabled': core_enabled(business,'bookings'), 'free_orders_only': business.business_type in ('solo','universal') and not business.online_booking and any(r['key']=='workorders' for r in enabled_modules), 'enabled_modules': enabled_modules, 'stock_enabled': any(r['key']=='inventory' for r in enabled_modules), 'staff_enabled': any(r['key']=='staff' for r in enabled_modules), 'more_items': [r for r in available(business) if r[0] not in placed], 'home_sections': home_choices(business), 'services_enabled': core_enabled(business,'services'), 'visible_sections': [k for k,_,_ in available(business)], 'nav_items': navigation(business, [('home', 'Главная', 'M3 10l9-7 9 7v11h-6v-7H9v7H3z'), ('bookings', labels['bookings'], 'M4 5h16v16H4z M8 3v4 M16 3v4 M4 10h16'), ('clients', 'Клиенты', 'M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2 M10 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M17 15a4 4 0 0 1 4 4v2'), ('services', labels['services'], 'M12 3l9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5'), ('settings', 'Ещё', 'M4 12h2 M11 12h2 M18 12h2')])[0]})
