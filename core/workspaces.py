from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from .models import Business
from django.db import transaction
from django.db.models.deletion import ProtectedError


def active_business(request):
    if not request.user.is_authenticated:
        return None
    qs = Business.objects.filter(owner=request.user)
    if 'active_business_id' in request.session:
        return qs.filter(pk=request.session['active_business_id']).first()
    business = qs.order_by('pk').first()
    if business:
        request.session['active_business_id'] = business.pk
    return business


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET', 'POST'])
def workspaces(request):
    current = active_business(request)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'switch':
            business = get_object_or_404(Business, owner=request.user, pk=request.POST.get('business') if request.POST.get('business', '').isdigit() else None)
            request.session['active_business_id'] = business.pk
            return redirect('/')
        if action == 'leave':
            request.session['active_business_id'] = None
            return redirect('workspaces')
    return render(request, 'workspaces.html', {'businesses': Business.objects.filter(owner=request.user).order_by('pk'), 'current': current})


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET', 'POST'])
def new_workspace(request):
    from .onboarding import setup_business
    return setup_business(request, None)


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET', 'POST'])
def delete_workspace(request, pk):
    business = get_object_or_404(Business, owner=request.user, pk=pk)
    error = ''
    if request.method == 'POST':
        try:
            with transaction.atomic():
                business = get_object_or_404(
                    Business.objects.select_for_update(), owner=request.user, pk=pk
                )
                if request.POST.get('confirmation') != business.name:
                    error = 'Название не совпадает. Введите его точно как указано.'
                else:
                    from .workspace_cleanup import purge
                    purge(business)
            if not error:
                if request.session.get('active_business_id') == pk:
                    request.session['active_business_id'] = None
                if not Business.objects.filter(owner=request.user).exists():
                    return redirect('new_workspace')
                return redirect('workspaces')
        except ProtectedError:
            error = 'Удаление невозможно из-за связанных данных. Изменения отменены.'
    return render(request, 'workspace_delete.html', {'business': business, 'error': error})
