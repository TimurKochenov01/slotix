"""Restricted assistant actions. The same validation and locking as the UI."""
import re
from django.db import transaction
from .constructor import (section_for,create_section,create_field,persist_record,
    display_value,link_labels,lock)
from .business_presets import PRESETS,apply_preset
from . import models as m

READ={'constructor_sections','constructor_templates','constructor_records'}
WRITE={'constructor_apply','constructor_create','constructor_record_create','constructor_record_update'}

def require_keys(args,allowed,required=()):
    if set(args)-set(allowed) or any(k not in args for k in required): raise ValueError('Некорректные параметры конструктора.')

def ai_section(b,key):
    section=section_for(b,key,enabled=False)
    from .ai_requirements import require
    require(b,section.nav_key)
    return section

def describe_plan(b,action,a):
    if action=='constructor_apply':
        require_keys(a,('template',),('template',))
        spec=PRESETS.get(a['template'])
        if not spec: raise ValueError('Конфигурация не найдена.')
        return 'Добавить конфигурацию «'+spec['label']+'». Модули: '+', '.join(spec['modules'])+'. Таблицы: '+', '.join(x['name'] for x in spec['sections'])+'. Существующие данные сохранятся.'
    if action=='constructor_create':
        require_keys(a,('name','description','statuses','fields'),('name',))
        fields=a.get('fields',[])
        if not isinstance(fields,list) or len(fields)>20 or any(not isinstance(x,dict) for x in fields): raise ValueError('До 20 полей в команде.')
        return 'Создать раздел '+str(a['name'])+'\n'+str(a.get('description',''))+'\nСтатусы: '+str(a.get('statuses','по умолчанию'))+'\nПоля: '+ '\n'.join(str(x) for x in fields)
    s=ai_section(b,a.get('section_id'))
    warning='В разделе есть правила автоматического создания заказа.\n' if m.Workflow.objects.filter(section=s,active=True,order_amount__isnull=False).exists() else ''
    return warning+('Добавить запись' if action=='constructor_record_create' else 'Изменить запись №'+str(a.get('id')))+' в разделе «'+s.name+'».\n'+ '\n'.join(f'{k}: {v}' for k,v in a.items() if k!='section_id')

def section_row(s):
    from .adaptive import linked_fields
    fields=list(linked_fields(s.business,s.fields.filter(archived=False,visible=True).select_related('relation_section')))
    return {'id':s.pk,'name':s.name,'count':s.records.filter(archived=False).count(),
            'note':'Поля: '+', '.join(f'{f.code} ({f.name}, {f.kind})'+(f' [раздел {f.relation_section_id}]' if f.relation_section_id else '') for f in fields)+
            '; статусы: '+', '.join(f'{st.pk}: {st.name}' for st in s.statuses.filter(archived=False))}

def record_row(b,s,r):
    from .adaptive import linked_fields
    flds=list(linked_fields(b,s.fields.filter(archived=False,visible=True)))
    return dict(id=r.pk,title=r.title,status=r.status.name if r.status else '—',day=str(r.due or ''),
                note='; '.join(f'{f.name}: {display_value(f,r,flds)}' for f in flds if f.kind!='file'))

@transaction.atomic
def execute(b,action,a):
    if action=='constructor_templates':
        require_keys(a,())
        return {'count':len(PRESETS),'rows':[{'name':v['label'],'note':key+': '+', '.join(t['name'] for t in v['sections'])} for key,v in PRESETS.items()]}
    if action=='constructor_sections':
        require_keys(a,('search',))
        qs=b.custom_sections.filter(archived=False)
        if a.get('search'): qs=qs.filter(name__icontains=str(a['search'])[:80])
        return {'count':qs.count(),'rows':[section_row(s) for s in qs[:50]]}
    if action=='constructor_records':
        require_keys(a,('section_id','search','id','status_id'),('section_id',))
        s=ai_section(b,a['section_id'])
        qs=s.records.filter(archived=False).select_related('status')
        if a.get('search'): qs=qs.filter(title__icontains=str(a['search'])[:120])
        if a.get('id'): qs=qs.filter(pk=a['id'])
        if a.get('status_id'): qs=qs.filter(status_id=a['status_id'])
        return {'count':qs.count(),'rows':[record_row(b,s,r) for r in qs[:50]]}
    b=lock(b)
    if action=='constructor_apply':
        require_keys(a,('template',),('template',))
        made=apply_preset(b,a['template'])
        return {'name':PRESETS[a['template']]['label'],'count':len(made),'rows':[section_row(s) for s in made]}
    if action=='constructor_create':
        require_keys(a,('name','description','statuses','fields'),('name',))
        fields=a.get('fields',[])
        if not isinstance(fields,list) or len(fields)>20 or any(not isinstance(x,dict) for x in fields): raise ValueError('До 20 полей в команде.')
        s=create_section(b,a['name'],a.get('description',''),a.get('statuses'))
        for f in fields:
            require_keys(f,('name','code','kind','required','visible','options','relation','expression'),('name','code','kind'))
            create_field(b,s,**f)
        return section_row(s)
    if action in ('constructor_record_create','constructor_record_update'):
        required=('section_id','id') if action.endswith('update') else ('section_id','title')
        require_keys(a,('section_id','id','title','status_id','due','values'),required)
        s=ai_section(b,a['section_id'])
        r=None
        if action.endswith('update'):
            r=s.records.filter(pk=a['id'],archived=False).first()
            if not r: raise ValueError('Запись не найдена.')
        elif 'id' in a: raise ValueError('Для создания не нужен ID.')
        from .adaptive import linked_fields
        definitions={f.code:f for f in linked_fields(b,s.fields.filter(archived=False).exclude(kind__in=('file','formula'))) if f.visible or not s.template_key.startswith('preset:')}
        values=a.get('values',{})
        if isinstance(values,dict):
            from .system40 import field_match
            canonical={}
            for code,v in values.items():
                k=code if code in definitions else field_match(b,s.nav_key,code)['code']
                if k in canonical:raise ValueError('Одно поле указано дважды.')
                canonical[k]=v
            values=canonical
        if not isinstance(values,dict) or set(values)-set(definitions): raise ValueError('Уточните коды полей конструктора.')
        data={'title':a.get('title',r.title if r else ''),'status':a.get('status_id',r.status_id if r else None),'due':a.get('due',r.due if r else None)}
        for code,f in definitions.items():
            v=values.get(code,r.values.get(code) if r else None)
            if f.kind=='boolean' and v is not None:
                if type(v) is not bool: raise ValueError('Для поля «'+f.name+'» требуется true или false.')
                v='yes' if v else 'no'
            data['v_'+code]=v
        r=persist_record(b,s,data,record_id=r.pk if r else None,include_files=False)
        return record_row(b,s,r)
    raise ValueError('Неизвестная команда конструктора.')

def direct(text):
    s=text.strip().rstrip('.!?').casefold()
    if s in ('покажи мои разделы конструктора','покажи разделы конструктора','покажи пользовательские разделы'):
        return [{'action':'constructor_sections','args':{}}]
    if s in ('покажи конфигурации бизнеса','покажи шаблоны crm','покажи конфигурации crm'):
        return [{'action':'constructor_templates','args':{}}]
    match=re.fullmatch(r'(?:подключи|примени) конфигурацию [«"]?(.+?)[»"]?',s)
    if match:
        target=match[1].strip();keys=[k for k,v in PRESETS.items() if target in (k,v['label'].casefold())]
        if len(keys)!=1: raise ValueError('Уточните название конфигурации. Напишите «Покажи конфигурации бизнеса».')
        return [{'action':'constructor_apply','args':{'template':keys[0]}}]
    return None
