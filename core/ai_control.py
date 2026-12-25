"""Server-side settings transactions. A preview runs identical validation and rolls back."""
import hashlib
import json
import re
from copy import deepcopy
from django.db import transaction
from django.utils import timezone
from . import ai_constructor
from .ai_configuration import catalog,change
from .business_presets import TABLES
from .constructor import create_field,create_section,lock
from .control_commands import AREAS,STYLE,registry,lookup,normalize
from .models import AIControlLog,CUSTOM_FIELD_TYPES,CustomField
from .navigation import available,selected_keys,home_keys,all_choices
from .shell import shell

ACTIONS={'crm_control','settings_change','home_change','constructor_create','constructor_apply'}
FIELDS=('module_preferences','name','description','color','notify_new','notify_changes','notify_hour','notify_day','online_booking')
LINKS={'client':'clients','staff':'staff','order':'workorders','product':'inventory'}

def snapshot(b):
    return {k:deepcopy(getattr(b,k)) for k in FIELDS}

def revision(b):
    state=[b.pk,b.owner_id,snapshot(b),
           list(b.custom_sections.order_by('pk').values_list('pk','name','archived','template_key')),
           list(CustomField.objects.filter(section__business=b).order_by('pk').values_list('pk','name','code','kind','archived','visible','required','position'))]
    return hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest()

def menus(b):
    return dict(pins=selected_keys(b),home=home_keys(b),
                side=[i['key'] for title,rows in shell(b)['menu_groups'][1:-1] for i in rows])

def labels(b):
    return {k:v for k,v,_ in all_choices(b)}

def names(keys,titles):
    return ' → '.join(titles.get(k,k) for k in keys) or 'пусто'

def controls(b):
    items=registry(b)
    menu=menus(b)
    nav=labels(b)
    for k,v in items.items():
        parent=k.split('.')[0]
        v['enabled']=v['enabled'] and items[parent]['enabled']
        v['caption']=v.get('display') or (items[parent]['label']+' / ' if '.' in k else '')+v['label']
        v['target']=v['label'] if not any(other!=k and normalize(x['label'])==normalize(v['label']) for other,x in items.items()) else k
        if k.startswith('custom_') or any(mark in v['target'] for mark in ('"',',','«','»')):v['target']=k
        v['page']=k in nav or k.startswith('preset:')
        v['pin']=k in menu['pins']
        v['home']=k in menu['home']
        v['side']=k in menu['side'] or v['pin']
        v['template_only']=k.startswith('preset:')
    return items


def report(b,text):
    n=normalize(text)
    if n in ('история настроек','покажи историю настроек','покажи историю изменений настроек'):
        return '\n\n'.join(timezone.localtime(x.created).strftime('%d.%m %H:%M')+' · '+x.summary for x in b.control_log.all()[:10]) or 'Изменений настроек через AI пока нет.'
    if n in ('покажи меню','покажи боковое меню','покажи избранное','покажи главную страницу','как настроено меню'):
        titles=labels(b)
        return '\n'.join(AREAS[k]+' · '+names(v,titles) for k,v in menus(b).items())+'\nИзбранное также видно вверху бокового меню.'
    if n in ('покажи доступные разделы','покажи все разделы','покажи все настройки','покажи настройки crm','покажи настройки','покажи все функции','покажи все модули','какие модули включены','какие модули у меня включены','покажи выключенные модули'):
        items=registry(b)
        groups={}
        for k,v in items.items():
            parent=k.split('.')[0]
            enabled=v['enabled'] and items[parent]['enabled']
            if 'выключенные' in n and enabled or 'включены' in n and not enabled:continue
            title='Готовые шаблоны' if k.startswith('preset:') else 'В разработке' if not v['ready'] else 'Включены' if enabled else 'Выключены'
            label=(items[parent]['label']+' / ' if '.' in k else '')+v['label']
            groups.setdefault(title,[]).append('• '+label+' ('+k+')')
        return '\n\n'.join(title+'\n'+'\n'.join(rows) for title,rows in groups.items()) or 'Нет подходящих настроек.'
    if n in ('помощь по настройкам','как настроить crm','покажи команды настроек'):
        return ('Попробуйте команды\n• Покажи все настройки\n• Включи продажи\n• Добавь в боковое меню раздел «Доставка»\n'
                '• Настрой избранное: Склад, Продажа товаров, Финансы\n• Добавь клиентов на главную\n'
                '• Создай раздел «Ремонт» с полями Адрес: текст, Цена: сумма\n• Покажи историю настроек\n• Отмени последнее изменение настроек')

def update(b,**args):
    change(b,args)
    b.refresh_from_db()
    items=catalog(b)
    if any(items[k]['enabled']!=value for k,value in args.get('changes',{}).items()):
        raise ValueError('Не удалось проверить состояние модулей.')
    if 'color' in args and b.color!=args['color']:raise ValueError('Не удалось сохранить цвет.')

def dependencies(b,kinds):
    keys={LINKS[k]:True for k in kinds if k in LINKS}
    if keys:update(b,changes=keys)

def ensure(b,ref):
    if ref.startswith('preset:'):
        spec=TABLES[ref.split(':',1)[1]]
        if b.custom_sections.filter(template_key=ref,archived=True).exists():
            raise ValueError('Раздел в архиве. Восстановите его в «Своих разделах».')
        section=create_section(b,spec['name'],statuses=spec['statuses'],template_key=ref,pin=False)
        for f in spec['fields']:create_field(b,section,**f)
        ref=section.nav_key
        b.refresh_from_db()
    if ref.startswith('custom_') and ref!='custom_tasks':
        s=b.custom_sections.get(pk=int(ref[7:]),archived=False)
        dependencies(b,s.fields.filter(archived=False).values_list('kind',flat=True))
    update(b,changes={ref:True})
    return ref

def set_area(b,zone,keys):
    if zone not in AREAS or len(set(keys))!=len(keys):raise ValueError('Проверьте область меню и повторяющиеся разделы.')
    allowed={k for k,_,_ in available(b)}
    if set(keys)-allowed:raise ValueError('Этот пункт не открывается отдельной страницей. Включите его как настройку.')
    p=b.module_preferences
    if zone=='pins':
        if len(keys)>4:raise ValueError('В избранном четыре места. Укажите, что заменить, или добавьте раздел на главную.')
        p['_navigation']=keys
        p['_side_hidden']=[k for k in p.get('_side_hidden',[]) if k not in keys]
        p['_home_navigation']=[k for k in home_keys(b) if k not in keys]
    elif zone=='home':
        overlap=set(keys)&set(selected_keys(b))
        if overlap:p['_navigation']=[k for k in selected_keys(b) if k not in overlap]
        p['_home_navigation']=keys
    else:
        p['_navigation']=[k for k in selected_keys(b) if k not in keys]
        p['_side_hidden']=sorted(allowed-set(keys)-set(selected_keys(b)))
        p['_side_order']=keys
    b.save(update_fields=['module_preferences'])
    b.refresh_from_db()
    if menus(b)[zone]!=keys:raise ValueError('Меню изменилось. Проверьте список разделов.')

def mutate(b,a):
    op=a.get('op')
    if op=='solo_orders':
        from .modules import CORE,module_rows
        keys=set(CORE)|{x['key'] for x in module_rows(b) if x['ready']}
        update(b,changes={k:k in ('workorders','finance') for k in keys},navigation=['workorders','finance'])
        b.module_preferences['_home_navigation']=[]
        b.save(update_fields=['module_preferences'])
        return
    if op=='contact_mode':
        from .adaptive import MODES
        if a.get('value') not in MODES:raise ValueError('Укажите режим работы с клиентами.')
        update(b,changes={'clients':a['value']=='base'})
        b.module_preferences['_manual_clients']=a['value']=='manual'
        b.save(update_fields=['module_preferences'])
        return
    if op in ('rename','layout'):
        from .system40 import change_layout
        change_layout(b,a)
        return
    if op=='undo':
        old=b.control_log.first()
        if not old or not old.previous:raise ValueError('Последнее изменение нельзя отменить автоматически. Данные сохранены.')
        if old.revision!=revision(b):raise ValueError('Настройки уже менялись. Отмена могла бы затронуть другие изменения.')
        for k in FIELDS:setattr(b,k,old.previous[k])
        b.save(update_fields=FIELDS)
        return
    if op in ('style','profile'):
        k,v=a['key'],a['value']
        if op=='style':
            if v not in STYLE.get(k,{}):raise ValueError('Неизвестное оформление.')
            b.module_preferences.setdefault('_appearance',{})[k]=v
            b.save(update_fields=['module_preferences'])
        else:
            if k not in ('name','description') or not isinstance(v,str) or not v.strip() or len(v)> (100 if k=='name' else 500):
                raise ValueError('Проверьте название или описание CRM.')
            setattr(b,k,v.strip())
            b.save(update_fields=[k])
        return
    zone=a.get('area')
    if op=='set':
        if not isinstance(a.get('names'),list) or not 1<=len(a['names'])<=50:raise ValueError('Уточните список разделов.')
        return set_area(b,zone,[ensure(b,lookup(b,name)) for name in a['names']])
    name=a['name']
    if op=='create':
        try:ref=lookup(b,name)
        except ValueError as exc:
            if not str(exc).startswith('Не нашёл'):raise
            if any(normalize(s)==normalize(name) for s in b.custom_sections.values_list('name',flat=True)):
                raise ValueError('Проверьте разделы в архиве.')
            ref=create_section(b,name,pin=False).nav_key
            b.refresh_from_db()
        op='show';zone='side'
    else:ref=lookup(b,name)
    if op=='widget':
        metric=a['metric']
        if metric:ref=ensure(b,ref)
        if not re.fullmatch(r'custom_\d+',ref):raise ValueError('Для виджета укажите свою таблицу.')
        section=b.custom_sections.get(pk=int(ref[7:]),archived=False)
        if metric not in ('','count'):
            matches=[f for f in section.fields.filter(archived=False,kind__in=('number','money','formula')) if normalize(f.name)==normalize(metric)]
            if len(matches)!=1:raise ValueError('Уточните название числового поля.')
            metric=matches[0].code
        metrics=b.module_preferences.setdefault('_custom_dashboard',{})
        if metric:metrics[ref]=metric
        else:metrics.pop(ref,None)
        b.save(update_fields=['module_preferences'])
        return
    if op=='field' and ref=='workorders':
        ensure(b,ref)
        fs=b.module_preferences.setdefault('_order_fields',[])
        title=a['field'].strip()
        if a['kind'] not in ('money','text','number','date') or not 1<=len(title)<=80 or len(fs)>=30:
            raise ValueError('Для заказов доступны текст, число, дата и сумма. До 30 полей.')
        if normalize(title) in {'название заказа','клиент','срок','стоимость','оплачено','статус','дата заказа'} or any(normalize(f['name'])==normalize(title) for f in fs):
            raise ValueError('Поле уже есть в заказах.')
        fs.append(dict(name=title,kind=a['kind'],code='extra_'+str(len(fs)+1)))
        b.save(update_fields=['module_preferences'])
        return
    if op=='field':
        if not re.fullmatch(r'custom_\d+',ref):raise ValueError('Дополнительные поля доступны в своих таблицах. Укажите название такой таблицы.')
        s=b.custom_sections.get(pk=int(ref[7:]),archived=False)
        kind=a['kind']
        if kind not in dict(CUSTOM_FIELD_TYPES) or kind in ('choice','relation','formula'):
            raise ValueError('Для этого типа нужны дополнительные параметры. Откройте настройки таблицы.')
        if any(normalize(v)==normalize(a['field']) for v in s.fields.filter(archived=False).values_list('name',flat=True)):
            raise ValueError('Такое поле уже есть.')
        dependencies(b,[kind])
        used=set(s.fields.values_list('code',flat=True))
        code=next('field_'+str(i) for i in range(1,len(used)+2) if 'field_'+str(i) not in used)
        create_field(b,s,code=code,name=a['field'],kind=kind)
        return
    if op=='enable':ensure(b,ref);return
    if op=='disable':
        if ref.startswith('preset:'):raise ValueError('Раздел ещё не создан.')
        update(b,changes={ref:False});return
    if op=='show':ref=ensure(b,ref)
    if ref not in labels(b):raise ValueError('Для этого раздела нет отдельной страницы. Проверьте список настроек.')
    current=menus(b)
    if op=='swap':
        other=lookup(b,a['other'])
        if not zone:
            choices=[k for k,v in current.items() if ref in v and other in v]
            if len(choices)!=1:raise ValueError('Укажите два раздела из одной области — избранного, главной или бокового меню.')
            zone=choices[0]
    if zone not in AREAS:raise ValueError('Уточните, где изменить меню.')
    keys=current[zone]
    if op in ('hide','show') and zone=='side':
        p=b.module_preferences
        hidden=set(p.get('_side_hidden',[]))
        if op=='hide':
            hidden.add(ref)
            p['_navigation']=[k for k in current['pins'] if k!=ref]
        else:hidden.discard(ref)
        p['_side_hidden']=sorted(hidden)
        b.save(update_fields=['module_preferences'])
        b.refresh_from_db()
        after=menus(b)
        if (ref in after['side']+after['pins'])!=(op=='show'):raise ValueError('Не удалось проверить боковое меню.')
        return
    if op=='show':
        if ref not in keys:keys.append(ref)
    elif ref not in keys:raise ValueError('Раздела нет в выбранной области. Напишите «Покажи меню».')
    elif op=='replace':
        keys[keys.index(ref)]=ensure(b,lookup(b,a['other']))
    elif op=='hide':keys.remove(ref)
    elif op=='move':
        if type(a['position'])!=int or not 1<=a['position']<=len(keys):raise ValueError('Номер позиции за пределами списка.')
        keys.remove(ref);keys.insert(a['position']-1,ref)
    elif op=='swap':
        if other not in keys:raise ValueError('Второй раздел отсутствует в выбранной области.')
        i,j=keys.index(ref),keys.index(other)
        keys[i],keys[j]=keys[j],keys[i]
    else:raise ValueError('Неизвестное действие меню.')
    set_area(b,zone,keys)

def execute(b,step):
    action=step['action']; a=step['args']
    if action=='crm_control':mutate(b,a)
    elif action=='settings_change':
        a=deepcopy(a)
        for k in ('navigation','nav_add','nav_remove'):
            if k in a:
                if not isinstance(a[k],list):raise ValueError('Уточните список избранного.')
                a[k]=[lookup(b,x) for x in a[k]]
        for k in ('navigation','nav_add'):
            if k in a:
                if not isinstance(a[k],list):raise ValueError('Уточните список избранного.')
                a[k]=[ensure(b,ref) for ref in a[k]]
        update(b,**a)
    elif action=='home_change':
        if set(a)!={'keys'} or not isinstance(a['keys'],list) or not a['keys']:raise ValueError('Укажите разделы главной страницы.')
        set_area(b,'home',[ensure(b,lookup(b,k)) for k in a['keys']])
    elif action in ('constructor_create','constructor_apply'):
        if action=='constructor_create':
            if any(normalize(v['label'])==normalize(a['name']) for v in registry(b).values()):
                raise ValueError('Раздел уже есть или доступен как шаблон. Напишите «Включи '+a['name']+'».')
        before=set(b.custom_sections.values_list('pk',flat=True))
        ai_constructor.execute(b,action,a)
        b.refresh_from_db()
        dependencies(b,CustomField.objects.filter(section__business=b).exclude(section_id__in=before).values_list('kind',flat=True))
        if action=='constructor_apply':
            from .business_presets import PRESETS
            update(b,changes=dict.fromkeys(PRESETS[a['template']]['modules'],True))
    else:raise ValueError('Изменение настроек оформите отдельной командой.')

def observe(b):
    items=catalog(b)
    sections={s.nav_key:s.name for s in b.custom_sections.filter(archived=False)}
    fields={(s,n,k) for s,n,k in CustomField.objects.filter(section__business=b,archived=False).values_list('section__name','name','kind')}
    config={(x.section_id,x.code):(x.name,x.visible,x.required,x.position) for x in CustomField.objects.filter(section__business=b,archived=False)}
    return items,menus(b),labels(b),sections,fields,snapshot(b),config

def difference(old,new):
    items,layout,titles,tables,fields,before,original=old
    current,menu,names_now,sections,now,after,config=new
    lines=[]
    for k in sorted(sections.keys()-tables.keys(),key=sections.get):
        lines.append('Новый раздел «'+sections[k]+'»')
    for key in sorted(set(config)&set(original)):
        f=config[key];prior=original[key]
        if f[:3]!=prior[:3]:
            lines.append(f'{prior[0]} → {f[0]} · '+('скрыто' if not f[1] else 'обязательно' if f[2] else 'видно'))
    for k in sorted(set(sections)&set(tables)):
        if tables[k]!=sections[k]:lines.append(tables[k]+' → '+sections[k])
    created=[(s,n,k) for s,n,k in now-fields if any(key not in original and sections.get('custom_'+str(key[0]))==s and value[0]==n for key,value in config.items())]
    for section in sorted({s for s,n,k in created}):
        values=[n+' ('+dict(CUSTOM_FIELD_TYPES)[k]+')' for s,n,k in sorted(created) if s==section]
        lines.append(section+' · '+', '.join(values))
    for k,row in current.items():
        if items.get(k,{}).get('enabled',False)!=row['enabled']:
            title=(current[k.split('.')[0]]['label']+' / ' if '.' in k else '')+row['label']
            lines.append(('Включить ' if row['enabled'] else 'Отключить ')+title)
    oldprefs=before['module_preferences']
    prefs=after['module_preferences']
    from .adaptive import MODES
    def client_mode(items,prefs):
        return 'base' if items['clients']['enabled'] else 'manual' if prefs.get('_manual_clients') else 'off'
    if client_mode(items,oldprefs)!=client_mode(current,prefs):
        lines.append('Режим клиентов — '+MODES[client_mode(current,prefs)]+'. Ранее сохранённые данные останутся в CRM.')
    from .system40 import BASE
    for module in sorted(set(prefs.get('_layouts',{}))|set(oldprefs.get('_layouts',{}))):
        old_layout=oldprefs.get('_layouts',{}).get(module,{})
        new_layout=prefs.get('_layouts',{}).get(module,{})
        if old_layout==new_layout:continue
        lines.append('Раздел · '+titles.get(module,module)+' → '+names_now.get(module,module))
        for key,label in BASE.get(module,{}).items():
            defaults=dict(label=label,visible=True,required=False)
            a=old_layout.get('fields',{}).get(key,defaults)
            z=new_layout.get('fields',{}).get(key,defaults)
            if any(a[k]!=z[k] for k in defaults):
                lines.append(a['label']+' → '+z['label']+' · '+('скрыто' if not z['visible'] else 'обязательно' if z['required'] else 'видно'))
    for f in prefs.get('_order_fields',[]):
        if f not in oldprefs.get('_order_fields',[]):
            lines.append('Заказы · новое поле «'+f['name']+'» · '+dict(CUSTOM_FIELD_TYPES)[f['kind']]+' (не меняет итог заказа)')
    for key in sorted(set(prefs.get('_custom_dashboard',{}))|set(oldprefs.get('_custom_dashboard',{}))):
        metric=prefs.get('_custom_dashboard',{}).get(key)
        if metric!=oldprefs.get('_custom_dashboard',{}).get(key):
            lines.append('Виджет «'+names_now.get(key,key)+'» · '+('Количество записей' if metric=='count' else 'Сумма поля '+metric if metric else 'убрать'))
    for k in menu:
        if menu[k]!=layout[k]:
            added=[x for x in menu[k] if x not in layout[k]]
            removed=[x for x in layout[k] if x not in menu[k]]
            if k=='side' and (added or removed):
                if added:lines.append('Боковое меню · добавить '+names(added,names_now))
                if removed:lines.append('Боковое меню · убрать из обычного списка '+names(removed,titles))
            else:lines.append(AREAS[k]+' · '+names(layout[k],titles)+' → ['+names(menu[k],names_now)+']')
    for k,title in [('name','Название'),('description','Описание'),('color','Цвет')]:
        if before[k]!=after[k]:lines.append(title+' · '+before[k]+' → '+after[k])
    for k,choices in STYLE.items():
        a=before['module_preferences'].get('_appearance',{}).get(k)
        v=after['module_preferences'].get('_appearance',{}).get(k)
        if a!=v:lines.append(choices.get(v,'Вернуть прежнее оформление устройства'))
    return lines,config!=original or sections!=tables or oldprefs.get('_order_fields')!=prefs.get('_order_fields')

@transaction.atomic
def process(b,steps,expected=None):
    b=lock(b)
    rev=revision(b)
    if expected and rev!=expected['revision']:raise ValueError('Настройки изменились после предпросмотра. Повторите запрос.')
    if not 1<=len(steps)<=12 or len(steps)>1 and any(x['args'].get('op')=='undo' for x in steps):
        raise ValueError('Разделите запрос на несколько команд.')
    old=observe(b)
    disabled=[x for x in steps if x['action']=='crm_control' and x['args'].get('op')=='disable']
    if len(disabled)>1:
        steps=[x for x in steps if x not in disabled]+[dict(action='settings_change',args=dict(changes={lookup(b,x['args']['name']):False for x in disabled}))]
    for step in sorted(steps,key=lambda x:x['args'].get('op')=='disable'):
        execute(b,step)
        b.refresh_from_db()
    new=observe(b)
    lines,structural=difference(old,new)
    if not lines:
        if expected:raise ValueError('Настройки уже изменились.')
        return None
    summary='\n'.join('• '+line for line in lines)
    if any(k.endswith('online') and v['enabled'] and not old[0].get(k,{}).get('enabled') for k,v in new[0].items()):
        summary+='\n• Станет доступна публичная онлайн-запись.'
    if structural:summary+='\nИзменение структуры таблиц автоматически не отменяется.'
    if not expected:
        transaction.set_rollback(True)
        return dict(steps=steps,summary=summary,revision=rev)
    if summary!=expected['summary']:raise ValueError('Предпросмотр устарел. Повторите команду.')
    undo=steps[0]['args'].get('op')=='undo'
    AIControlLog.objects.create(business=b,actor=b.owner,summary=summary,
        previous={} if structural or undo else old[5],revision=revision(b))
    return 'Готово. Настройки сохранены и проверены.\n'+summary+'\nДанные не удалены.'

def propose(b,steps,session):
    plan=process(b,steps)
    if not plan:return 'Уже настроено. Изменения не нужны. Текущее расположение разделов можно проверить командой «Покажи меню».'
    session[f'ai_pending_{b.pk}']=dict(control=plan,time=timezone.now().timestamp())
    return 'Проверьте изменения для «'+b.name+'»\n'+plan['summary']+'\nПодтвердите или отмените операцию.'
