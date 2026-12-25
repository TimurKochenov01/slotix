from .group_payments import paid, pay, refund, history
from .resource_schedule import validate_group
from decimal import Decimal
from uuid import uuid4
from datetime import timedelta
from django import forms
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from .models import Business, Staff, Client, ClientPass, PassAttendance, GroupSession, GroupParticipant, Booking, Room, RentalSession
from .modules import module_rows, core_enabled
from .workspaces import active_business

class SessionForm(forms.ModelForm):
    repeat = forms.IntegerField(label="Количество еженедельных занятий", min_value=1, max_value=52, initial=1, required=False)
    class Meta:
        model = GroupSession
        fields = ['name','trainer','start','end','capacity','price','room']
        widgets = {k: forms.DateTimeInput(attrs={'type':'datetime-local'}, format='%Y-%m-%dT%H:%M') for k in ('start','end')}
    def clean(self):
        d = super().clean()
        if d.get('start') and d.get('end') and d['end'] <= d['start']:
            raise forms.ValidationError('Окончание должно быть позже начала.')
        return d

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def groups(request):
    b = active_business(request)
    if not b or not b.setup_completed: return redirect('/')
    enabled = {r['key'] for r in module_rows(b) if r['selected']}
    if 'groups' not in enabled: return redirect('module_settings')
    writable = b.access_active and 'staff' in enabled and core_enabled(b,'clients')
    action = request.POST.get('action')
    form = SessionForm(request.POST if action == 'add' else None)
    form.fields['trainer'].queryset = Staff.objects.filter(business=b,active=True)
    form.fields['room'].queryset = Room.objects.filter(business=b)
    if 'rooms' not in enabled: form.fields.pop('room')
    error = ''
    if request.method == 'POST' and writable:
        try:
            with transaction.atomic():
                Business.objects.filter(pk=b.pk).update(name=F("name"))
                Business.objects.select_for_update().get(pk=b.pk)
                if action == 'add':
                    if form.is_valid():
                        s = form.save(commit=False); s.business = b
                        for i in range(form.cleaned_data.get('repeat') or 1):
                            candidate=GroupSession(business=b,name=s.name,trainer=s.trainer,room=s.room,start=s.start+timedelta(weeks=i),end=s.end+timedelta(weeks=i),capacity=s.capacity,price=s.price)
                            validate_group(candidate)
                            candidate.save()
                        return redirect('groups')
                else:
                    s = get_object_or_404(GroupSession.objects.select_for_update(),business=b,pk=request.POST.get('session'))
                    if action in ('pay','refund'):
                        p=get_object_or_404(s.participants.select_for_update(),pk=request.POST.get('participant'))
                        amount=forms.DecimalField(min_value=Decimal('.01'),max_digits=10,decimal_places=2).clean(request.POST.get('amount')) if request.POST.get('amount') else None
                        token=request.POST.get('token') or None
                        if token: token=str(forms.UUIDField().clean(token))
                        method=request.POST.get('method','unknown')
                        if action=='pay':
                            if p.subscription_id or p.status=='cancelled' or s.status=='cancelled': raise ValueError('Оплата недоступна.')
                            pay(p,amount,method,token)
                        else:
                            if amount is None: raise ValueError('Укажите сумму возврата.')
                            refund(p,amount,method,token)
                        return redirect('groups')
                    if s.status != 'planned': raise ValueError('Занятие закрыто.')
                    if action == 'edit':
                        if s.participants.exclude(status='planned').exists(): raise ValueError('Посещаемость уже отмечена.')
                        edit=SessionForm(request.POST,instance=s)
                        edit.fields.pop('repeat')
                        edit.fields['trainer'].queryset=Staff.objects.filter(business=b,active=True)
                        edit.fields['room'].queryset=Room.objects.filter(business=b)
                        if 'rooms' not in enabled: edit.fields.pop('room')
                        if not edit.is_valid(): raise ValueError('; '.join(e for es in edit.errors.values() for e in es))
                        changed=edit.save(commit=False)
                        if changed.capacity<s.participants.exclude(status='cancelled').count(): raise ValueError('Лимит меньше числа записанных участников.')
                        validate_group(changed)
                        changed.save()
                        return redirect('groups')
                    elif action == 'join':
                        c = get_object_or_404(Client,business=b,pk=request.POST.get('client'))
                        if s.participants.filter(client=c).exists(): raise ValueError('Клиент уже записан.')
                        if s.participants.exclude(status='cancelled').count() >= s.capacity: raise ValueError('Нет свободных мест.')
                        p = None
                        if request.POST.get('subscription'):
                            if 'passes' not in enabled: raise ValueError('Включите абонементы.')
                            p = get_object_or_404(ClientPass,business=b,client=c,pk=request.POST['subscription'])
                            if p.frozen or not p.remaining or (p.expiry and p.expiry < timezone.localtime(s.start).date()): raise ValueError('Абонемент недоступен.')
                        GroupParticipant.objects.create(session=s,client=c,subscription=p,price=0 if p else s.price)
                    elif action in ('attend','absent','remove','undo'):
                        p = get_object_or_404(s.participants.select_for_update(),pk=request.POST.get('participant'))
                        if action == 'undo':
                            if paid(p): raise ValueError('Оплаченное посещение нельзя отменить без возврата.')
                            if p.status=='cancelled' and s.participants.exclude(status='cancelled').count()>=s.capacity: raise ValueError('Нет свободных мест.')
                            if p.status == 'done' and p.attendance_id:
                                attendance=p.attendance
                                ClientPass.objects.filter(pk=p.subscription_id,business=b).update(remaining=F('remaining')+1)
                                p.attendance=None; p.save(update_fields=['attendance']); attendance.delete()
                            p.status='planned'; p.save(update_fields=['status']); return redirect('groups')
                        if p.status != 'planned': raise ValueError('Посещаемость уже отмечена.')
                        if action in ('remove','absent') and paid(p): raise ValueError('Сначала оформите возврат оплаты.')
                        if action == 'remove':
                            if history(p): raise ValueError('Для сохранения истории платежей отметьте неявку.')
                            p.delete()
                        elif action == 'absent': p.status='cancelled'; p.save(update_fields=['status'])
                        else:
                            if s.start > timezone.now(): raise ValueError('Занятие ещё не началось.')
                            if p.subscription_id:
                                if 'passes' not in enabled: raise ValueError('Включите абонементы.')
                                sub = ClientPass.objects.select_for_update().get(pk=p.subscription_id,business=b,client=p.client)
                                if sub.frozen or (sub.expiry and sub.expiry < timezone.localtime(s.start).date()) or not ClientPass.objects.filter(pk=sub.pk,remaining__gt=0).update(remaining=F('remaining')-1): raise ValueError('Абонемент недоступен.')
                                p.attendance=PassAttendance.objects.create(subscription=sub)
                            p.status='done'; p.save(update_fields=['status','attendance'])
                    elif action == 'finish':
                        if s.end > timezone.now(): raise ValueError('Занятие ещё не закончилось.')
                        if s.participants.filter(status='planned').exists(): raise ValueError('Отметьте всех участников.')
                        s.status='done'; s.save(update_fields=['status'])
                    elif action == 'cancel':
                        if any(paid(p) for p in s.participants.all()): raise ValueError('Есть платежи. Сначала оформите возврат.')
                        if s.participants.filter(status='done').exists(): raise ValueError('Есть отмеченные посещения; завершите занятие.')
                        s.participants.update(status='cancelled'); s.status='cancelled'; s.save(update_fields=['status'])
                    return redirect('groups')
        except (ValueError,forms.ValidationError) as exc: error=str(exc)
    sessions=GroupSession.objects.filter(business=b).select_related('trainer','room').prefetch_related('participants__client','participants__subscription').order_by('-start')
    status=request.GET.get('status','all')
    query=request.GET.get('q','').strip()[:120]
    if status in ('planned','done','cancelled'): sessions=sessions.filter(status=status)
    if query: sessions=sessions.filter(Q(name__icontains=query)|Q(trainer__name__icontains=query))
    if request.GET.get('day'):
        try: sessions=sessions.filter(start__date=forms.DateField().clean(request.GET['day']))
        except forms.ValidationError: error=error or 'Некорректная дата.'
    for session in sessions:
        session.occupied=sum(p.status!='cancelled' for p in session.participants.all())
        session.free=max(0,session.capacity-session.occupied)
        session.can_edit=session.status=='planned' and all(p.status=='planned' for p in session.participants.all())
        if session.can_edit:
            edit=SessionForm(instance=session,auto_id=f"group_{session.pk}_%s")
            edit.fields.pop('repeat')
            edit.fields['trainer'].queryset=Staff.objects.filter(business=b,active=True)
            edit.fields['room'].queryset=Room.objects.filter(business=b)
            if 'rooms' not in enabled: edit.fields.pop('room')
            session.edit_form=edit
        session.received=Decimal(0)
        for p in session.participants.all():
            p.payment_rows=history(p)
            p.received=sum((Decimal(r['amount']) for r in p.payment_rows),Decimal(0))
            p.debt=p.price-p.received if p.status!='cancelled' else Decimal(0)
            p.payment_token=uuid4()
            session.received+=p.received
    return render(request,'groups.html',dict(business=b,form=form,error=error,writable=writable,sessions=sessions,clients=b.clients.all(),passes=ClientPass.objects.filter(business=b,frozen=False,remaining__gt=0).select_related('client') if 'passes' in enabled else [],status=status,query=query,day=request.GET.get('day','')))
