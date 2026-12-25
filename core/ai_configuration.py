"""Validated configuration operations for the assistant."""
from django.db import transaction
from .models import Business
from .modules import CATALOG, CORE, FEATURES, module_rows, core_enabled, feature_rows
from .navigation import available, selected_keys, all_choices
from .industry import theme_color


def catalog(b):
    rows = module_rows(b) + [dict(key=k,label=v[0],ready=True,selected=core_enabled(b,k)) for k,v in CORE.items()]
    result = {r['key']: dict(label=r['label'], enabled=bool(r['selected']), ready=r['ready']) for r in rows}
    for r in rows:
        k=r['key']
        for f in feature_rows(b,k,CORE[k][1] if k in CORE else FEATURES.get(k,[])):
            result[f['key']]=dict(label=f['label'],enabled=bool(f['selected']),ready=f['ready'] and r['ready'])
    for k,label,value in [('notify_new','Уведомления о новых записях',b.notify_new),('notify_changes','Уведомления о переносах и отменах',b.notify_changes),('notify_hour','Напоминание за час',b.notify_hour),('notify_day','Напоминание за день',b.notify_day),('completed_work','Выполненные работы',(b.module_preferences or {}).get('completed_work',False))]:
        result[k]=dict(label=label,enabled=bool(value),ready=True)
    return result


def describe(b):
    items=catalog(b)
    return '\n'.join(f"{items[k.split('.')[0]]['label'] + ' / ' if '.' in k else ''}{v['label']}: {'ещё не реализовано' if not v['ready'] else 'включено' if v['enabled'] else 'выключено'}" for k,v in items.items())+'\nЦвет: '+b.color+'\nМеню: '+', '.join(dict((k,l) for k,l,_ in all_choices(b))[k] for k in selected_keys(b))


@transaction.atomic
def change(b,args, *, preview_only=False):
    b=Business.objects.select_for_update().get(pk=b.pk,owner_id=b.owner_id)
    if not b.access_active or not b.setup_completed: raise ValueError('CRM недоступна для изменения.')
    if set(args)-{'changes','color','navigation','nav_add','nav_remove'}: raise ValueError('Неизвестный параметр настройки.')
    changes=args.get('changes',{})
    if not isinstance(changes,dict): raise ValueError('Некорректные настройки.')
    changes=dict(changes)
    items=catalog(b)
    from .ai_requirements import DEPENDENCIES as dependencies
    for k in list(changes):
        if changes[k] is True:
            for name in dependencies:
                if name.startswith(k+'.') and changes.get(name,items.get(name,{}).get('enabled')):
                    changes.setdefault(name,True)
    pending=list(changes)
    for k in pending:
        if k not in items or not items[k]['ready'] or type(changes[k]) is not bool: raise ValueError('Настройка недоступна: '+items.get(k,{}).get('label',str(k)))
        if changes[k] is True:
            for dep in dependencies.get(k, (k.split('.')[0],) if '.' in k else ()):
                if changes.get(dep) is False: raise ValueError('Противоречивые настройки: '+items[dep]['label'])
                if dep not in changes and (not items[dep]['enabled'] or dep in dependencies):
                    changes[dep]=True; pending.append(dep)
    prefs=dict(b.module_preferences or {}); features=dict(prefs.get('_features',{})); nav=selected_keys(b); messages=[]
    for k,v in changes.items():
        if k not in items or not items[k]['ready'] or type(v) is not bool: raise ValueError('Настройка недоступна: '+items.get(k,{}).get('label',str(k)))
        if '.' in k: features[k]=v
        elif k in ('notify_hour','notify_day','notify_new','notify_changes'): setattr(b,k,v)
        else: prefs[k]=v
        messages.append(items[k]['label']+': '+('включено' if v else 'выключено'))
    if 'clients' in changes:prefs['_manual_clients']=False
    for core in CORE:
        prefs.setdefault(core,items[core]['enabled'])
    prefs['_features']=features; b.module_preferences=prefs
    b.online_booking=changes.get('online',b.online_booking)
    for name,required in dependencies.items():
        if name not in items or name in ('online','completed_work','notify_day','notify_hour'): continue
        if not items[name]['enabled'] or changes.get(name) is False: continue
        if '.' in name and not changes.get(name.split('.')[0],items[name.split('.')[0]]['enabled']): continue
        for dep in required:
            if changes.get(dep) is False:
                raise ValueError('Сначала отключите «'+items[name]['label']+'». Для этой функции нужен раздел «'+items[dep]['label']+'».')
    dependencies=('bookings','clients','services','staff')
    active=lambda k: core_enabled(b,k) if k in CORE else any(r['key']==k and r['selected'] for r in module_rows(b))
    if any(k in changes for k in (*dependencies,'online')) and b.online_booking and not all(active(k) for k in dependencies):
        if changes.get('online') is True: raise ValueError('Для онлайн-записи нужны записи, клиенты, услуги и сотрудники. Включите их вместе.')
        b.online_booking=False; messages.append('Онлайн-запись отключена из-за зависимостей.')
    prefs['online']=b.online_booking
    if 'groups' in changes and active('groups') and not all(active(k) for k in ('staff','clients')):
        raise ValueError('Для групповых занятий нужны сотрудники и клиенты. Измените настройки вместе.')
    if 'outlets' in changes and active('outlets') and not active('inventory'): raise ValueError('Для филиалов нужен склад.')
    if 'stockdocs' in changes and active('stockdocs') and not active('inventory'): raise ValueError('Для закупок и производства нужен склад.')
    if 'sales' in changes and active('sales') and not active('inventory'):
        raise ValueError('Для продажи товаров необходим склад.')
    if changes.get('bookings') is False:
        if any(changes.get(k) is True for k in ('notify_hour','notify_day')): raise ValueError('Для напоминаний включите записи.')
        b.notify_hour=b.notify_day=False
    if changes.get('workorders') is False:
        if changes.get('completed_work') is True: raise ValueError('Для выполненных работ включите заказы.')
        prefs['completed_work']=False
    if 'hourly' in changes and active('hourly') and not active('rooms'): raise ValueError('Для почасовых тарифов нужны помещения.')
    for k,v in changes.items():
        if '.' in k and v and not active(k.split('.')[0]): raise ValueError('Сначала включите родительский раздел: '+items[k.split('.')[0]]['label'])
    allowed={k for k,_,_ in available(b)}
    for key in ('navigation','nav_add','nav_remove'):
        if key in args and (not isinstance(args[key],list) or any(not isinstance(k,str) for k in args[key])): raise ValueError('Некорректный список меню.')
    if 'navigation' in args: nav=args['navigation']
    else: nav=[k for k in nav if k in allowed and k not in args.get('nav_remove',[])] + args.get('nav_add',[])
    nav=list(dict.fromkeys(nav))
    if any(k not in allowed for k in nav) or len(nav)>4: raise ValueError('В меню можно разместить до четырёх включённых разделов. Уточните состав меню.')
    prefs['_navigation']=nav
    if any(k in args for k in ('navigation','nav_add','nav_remove')): messages.append('Нижнее меню обновлено.')
    if 'color' in args:
        color=args['color']
        if not isinstance(color,str) or theme_color(color)!=color: raise ValueError('Некорректный цвет.')
        b.color=color; messages.append('Цвет оформления: '+color)
    if not messages: raise ValueError('Уточните, что изменить.')
    if preview_only: return '\n'.join(messages)
    b.save(update_fields=['module_preferences','online_booking','notify_hour','notify_day','notify_new','notify_changes','color'])
    return 'Настройки сохранены.\n'+'\n'.join(messages)+'\nСуществующие данные не удалены.'
