from datetime import timedelta

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import Booking, Business, Client, Staff


@staff_member_required
@require_http_methods(['GET', 'POST'])
def platform_dashboard(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden('Доступ только владельцу платформы.')

    now = timezone.now()
    if request.method == 'POST':
        action = request.POST.get('action')
        if action not in {'extend', 'trial', 'lifetime_on', 'lifetime_off'}:
            return HttpResponseBadRequest('Неизвестное действие.')
        try:
            business_id = int(request.POST.get('business_id', ''))
            if business_id <= 0 or business_id > 9223372036854775807:
                raise ValueError()
        except (TypeError, ValueError):
            return HttpResponseBadRequest('Некорректный идентификатор.')
        with transaction.atomic():
            business = get_object_or_404(
                Business.objects.select_for_update(), pk=business_id
            )
            if action == 'extend':
                business.paid_until = max(now, business.access_until) + timedelta(days=30)
                business.save(update_fields=['paid_until'])
            elif action == 'trial':
                business.trial_until = max(now, business.trial_until) + timedelta(days=14)
                business.save(update_fields=['trial_until'])
            else:
                business.lifetime = action == 'lifetime_on'
                business.save(update_fields=['lifetime'])
        messages.success(request, 'Доступ обновлён.')
        return redirect('platform_dashboard')

    businesses = Business.objects.select_related('owner').order_by('name', 'pk')
    active = Q(lifetime=True) | Q(trial_until__gt=now) | Q(paid_until__gt=now)
    query = request.GET.get('q', '').strip()[:100]
    return render(request, 'platform_dashboard.html', {
        'total': businesses.count(),
        'active': businesses.filter(active).count(),
        'expired': businesses.exclude(active).count(),
        'paid': businesses.filter(lifetime=False, paid_until__gt=now).count(),
        'clients': Client.objects.count(),
        'staff_count': Staff.objects.count(),
        'bookings': Booking.objects.count(),
        'businesses': businesses.filter(Q(name__icontains=query) | Q(slug__icontains=query) | Q(owner__username__icontains=query)),
        'query': query,
    })
