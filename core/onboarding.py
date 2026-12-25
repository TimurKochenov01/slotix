"""First CRM and additional workspaces share a session-bound, reviewable draft."""
from uuid import uuid4
import logging
from django.shortcuts import redirect,render
from django.db import transaction,IntegrityError
from django.core.exceptions import ValidationError
from . import setup_planner as sp
from .models import Business,CustomRule
from .constructor import create_section,create_field,clean_text
from .industry import theme_color

@transaction.atomic
def install(owner,business,draft):
    plan=sp.complete(draft['plan'])
    if plan!=draft['plan'] or not plan['keys']: raise ValueError('Проверьте состав CRM ещё раз.')
    name=clean_text(draft['name'],100)
    if business:
        b=Business.objects.select_for_update().get(owner=owner,pk=business.pk)
        if b.setup_completed: raise ValueError('Настройка этой CRM уже завершена.')
    else:
        b=Business(owner=owner,slug=draft['slug'])
    b.name=name
    b.business_type='universal'
    b.setup_completed=True
    b.online_booking=False
    b.color=theme_color(draft['color'])
    prefs=dict(b.module_preferences or {})
    prefs.update({k:k in plan['keys'] for k in sp.MODULES})
    prefs.update(activity=plan['activity'],online=False,_features={k:k in plan['features'] for k in sp.SWITCHES})
    b.module_preferences=prefs
    b.save()
    mapping={};references={};dashboard={}
    tables=[('t_'+k,t) for k,t in sp.TABLES.items()]+[('x_'+str(i),t) for i,t in enumerate(plan['custom'])]
    for key,t in tables:
        if key not in plan['keys']: continue
        template='preset:'+key[2:] if key.startswith('t_') else ''
        section=create_section(b,t['name'],statuses=t['statuses'],template_key=template,pin=False)
        mapping[key]=section.nav_key
        references[t['name']]=section.pk
        prefs[section.nav_key]=True
        for field in t['fields']:
            args=dict(field)
            if args['kind']=='relation': args['relation']=references[args['relation']]
            create_field(b,section,**args)
        if t.get('task'):
            CustomRule.objects.create(section=section,event='create',task_title=t['task'],name='При добавлении записи',due_days=0)
        if t.get('metric'): dashboard[section.nav_key]=t['metric']
    for k,attr in [('nav','_navigation'),('home','_home_navigation')]:
        prefs[attr]=[mapping.get(key,key) for key in plan[k]]
    prefs['_custom_dashboard']=dashboard
    b.module_preferences=prefs
    b.save(update_fields=['module_preferences'])
    return b

def user_selection(old,d):
    choices=sp.options(old)
    keys=sp.names(d.getlist('keys'),choices)
    if not keys: raise ValueError('Выберите хотя бы один модуль или раздел.')
    nav=[v for v in d.getlist('nav') if v and v in keys]
    if len(nav)>4 or len(set(nav))!=len(nav): raise ValueError('Выберите до четырёх разных вкладок.')
    plan=sp.complete(dict(old,keys=keys,nav=nav,features=[f for f in sp.names(d.getlist('features'),sp.SWITCHES) if f.split('.')[0] in keys],home=d.getlist('home'),activity=clean_text(d.get('activity',''),100)))
    return plan,[choices[k] for k in plan['keys'] if k not in keys]

def setup_business(request,business):
    key='setup36_%s_%s'%(request.user.pk,business.pk if business else 'new')
    draft=request.session.get(key)
    if not draft:
        draft=dict(slug=uuid4().hex[:24],name=business.name if business else '',history=[],color=business.color if business else '#6554E8',mode='ai',plan=None,review=False,revision=uuid4().hex,text='')
    error=''
    if request.method=='POST':
        d=request.POST
        action=d.get('action')
        if d.get('revision')!=draft['revision']:
            error='Этот черновик изменился. Проверьте актуальные настройки.'
        elif action=='reset':
            request.session.pop(key,None)
            return redirect(request.path)
        else:
            try:
                if 'name' in d and not (draft['review'] and draft['name']): draft['name']=clean_text(d['name'],100,False)
                if 'color' in d: draft['color']=theme_color(d['color'])
                if 'description' in d: draft['text']=d['description'].strip()[:2400]
                if action in ('ask','manual') and draft['plan'] and d.get('activity') and d.getlist('keys'):
                    draft['plan'],draft['added']=user_selection(draft['plan'],d)
                if action=='ask':
                    message=clean_text(draft['text'],2400)
                    history=draft['history']+[dict(role='user',content=message)]
                    try:
                        plan,reply=sp.ask_model(request.user,history,draft['plan'])
                    except Exception as exc:
                        logging.getLogger(__name__).warning('CRM setup unavailable: %s',type(exc).__name__)
                        raise ValueError('Не удалось получить конфигурацию от Groq. Текст и предыдущий вариант сохранены. Повторите отправку или выберите шаблон либо ручную настройку.')
                    draft.update(history=(history+[dict(role='assistant',content=reply)])[-16:],text='',mode='ai',review=False)
                    if plan['keys']: draft['plan']=plan
                elif action=='templates':
                    selected=d.getlist('preset')
                    if not selected: raise ValueError('Выберите хотя бы одну конфигурацию.')
                    draft.update(plan=sp.build(dict(presets=selected)),mode='templates',review=False)
                elif action=='manual':
                    if not draft['plan']: draft['plan']=sp.build(dict(modules=['clients','finance']))
                    draft.update(mode='manual',review=False)
                elif action=='review' and draft['plan']:
                    plan,added=user_selection(draft['plan'],d)
                    draft.update(plan=plan,review=True,added=added)
                elif action=='confirm' and draft.get('review'):
                    b=install(request.user,business,draft)
                    request.session['active_business_id']=b.pk
                    request.session.pop(key,None)
                    return redirect('/')
                elif action=='edit': draft['review']=False
                else: raise ValueError('Сначала проверьте конфигурацию.')
            except (ValueError,ValidationError) as exc: error=str(exc)
            except IntegrityError: error='Не удалось сохранить CRM. Проверьте, не создана ли она в другой вкладке.'
            draft['revision']=uuid4().hex
            request.session[key]=draft
            if not error: return redirect(request.path+('#review' if draft['review'] else '#configuration' if action in ('manual','templates','edit') else '#chat'))
    request.session[key]=draft
    p=draft['plan']
    ctx=dict(draft=draft,presets=sp.PRESETS,error=error,business=business)
    if p:
        choices=sp.options(p)
        rows=[]
        for k,label in choices.items():
            table=sp.TABLES[k[2:]] if k.startswith('t_') else p['custom'][int(k[2:])] if k.startswith('x_') else None
            rows.append(dict(key=k,label=label,selected=k in p['keys'],features=[(f,l) for f,l in sp.SWITCHES.items() if f.startswith(k+'.')],table=table))
        ctx.update(rows=rows,plan=p,navslots=(p['nav']+['']*4)[:4],tabs=[choices[k] for k in p['nav']],cards=[choices[k] for k in p['home']])
    return render(request,'launch.html',ctx)

configure_business=setup_business
