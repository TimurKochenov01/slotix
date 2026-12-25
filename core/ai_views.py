from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.views.decorators.http import require_http_methods
from django.views.decorators.clickjacking import xframe_options_exempt
from .workspaces import active_business
from .ai_agent import ask, perform
from .models import Client
from django.http import JsonResponse
from django.core.exceptions import ValidationError
from datetime import date, time
from django.utils import timezone
from .ai_display import cards

@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def ai_chat(request):
    b=active_business(request)
    if not b or not b.setup_completed: return redirect('/')
    key=f'ai_chat_{b.pk}'
    history=request.session.get(key,[])
    started=timezone.now().isoformat()
    from .ai_control import snapshot,controls
    before=snapshot(b)
    async_chat=request.headers.get('X-Slotix-Chat')=='1'
    if async_chat and request.POST.get('space')!=str(b.pk):
        return JsonResponse({'error':'CRM изменилась'},status=409)

    def current_token():
        pending=request.session.get(f'ai_pending_{b.pk}') or {}
        return str(pending.get('time',''))
    if request.method=='POST' and 'confirm_token' in request.POST and request.POST['confirm_token']!=current_token():
        return JsonResponse({'error':'Подтверждение устарело. Обновите чат.'},status=409)

    def reply(text,answer,structured):
        pair=[dict(role='user',text=text,at=started),
              dict(role='assistant',text=answer,cards=structured,at=timezone.now().isoformat())]
        request.session[key]=(history+pair)[-20:]
        if not async_chat:
            return redirect('ai_chat')
        pending=request.session.get(f'ai_pending_{b.pk}') or {}
        b.refresh_from_db()
        return render(request,'ai_reply.html',dict(history=pair,business=b,confirm_token=current_token(),refresh_shell=before!=snapshot(b),
            pending=bool(pending),activation_pending=bool(pending.get('activation'))))
    if request.method=='GET' and 'client_search' in request.GET:
        from .modules import core_enabled
        from .text_search import matches
        q=request.GET['client_search'].strip()[:120]
        rows=[]
        if q and core_enabled(b,'clients'):
            qs=Client.objects.filter(business=b).order_by('name','pk')
            ids=matches(qs.values_list('pk','name').iterator(),q)
            rows=list(qs.filter(pk__in=ids).values('id','name')[:10])
        response=JsonResponse({'clients':rows})
        response['Cache-Control']='no-store'
        return response
    if request.method=='POST' and request.POST.get('quick_payment')=='1':
        from .booking_payments import accept
        from .ai_bookings import booking_result
        try:
            if request.session.get(f'ai_pending_{b.pk}'): raise ValueError('Сначала завершите ожидающее подтверждение.')
            from .ai_requirements import require
            require(b,'bookings')
            token=request.POST['token']
            if len(token)!=32 or any(c not in '0123456789abcdef' for c in token): raise ValueError('Некорректный ключ оплаты.')
            booking=accept(b,int(request.POST['booking_id']),request.POST['amount'],request.POST['method'],token)
            result=booking_result(booking)
            answer='Оплата принята. Оплачено: '+result['paid']+' ₽. Остаток: '+result['debt']+' ₽.'
            structured=cards([{'action':'booking_pay','result':result}])
        except (ValueError,KeyError,ValidationError) as exc:
            answer='Не удалось принять оплату: '+str(exc); structured=[]
        return reply('Принять оплату',answer,structured)
    if request.method=='POST' and request.POST.get('quick_booking')=='1':
        display_key=f'ai_display_{b.pk}'
        request.session.pop(display_key,None)
        try:
            if request.session.get(f'ai_pending_{b.pk}'): raise ValueError('Сначала завершите ожидающее подтверждение.')
            day=date.fromisoformat(request.POST['day']); slot=time.fromisoformat(request.POST['slot'])
            if not 0 <= (day-timezone.localdate()).days <= 365: raise ValueError('Дата вне допустимого периода.')
            name=request.POST.get('client_name','').strip()
            if not name or len(name)>120: raise ValueError('Введите имя клиента.')
            args={'staff_id':int(request.POST['staff_id']),'service_id':int(request.POST['service_id']),'start':f'{day}T{slot:%H:%M}','client_name':name}
            if request.POST.get('client_id'): args['client_id']=int(request.POST['client_id'])
            answer=perform(b,[{'action':'booking_create','args':args}],request.session,f'ai_audit_{b.pk}')
        except (ValueError,KeyError,ValidationError) as exc:
            answer='Не удалось создать запись: '+str(exc)
        structured=cards(request.session.pop(display_key,[]))
        return reply('Создать запись на '+request.POST.get('slot','')[:5],answer,structured)
    if request.method=='POST':
        text=request.POST.get('message','')
        if text.strip():
            display_key=f'ai_display_{b.pk}'
            request.session.pop(display_key,None)
            if len(text)>2000:
                text=text[:150]+'…'
                request.session.pop(f'ai_pending_{b.pk}',None)
                answer='Сообщение длиннее 2000 символов. Разделите его на части. Ничего не изменено.'
            else:
                answer=ask(b,text,history,request.session)
            structured=cards(request.session.pop(display_key,[]))
            return reply(text,answer,structured)
        return redirect('ai_chat')
    return render(request,'ai_chat.html',{'confirm_token':current_token(),'controls':controls(b),'history':history,'business':b,'pending':bool(request.session.get(f'ai_pending_{b.pk}')),'activation_pending':bool((request.session.get(f'ai_pending_{b.pk}') or {}).get('activation'))})
