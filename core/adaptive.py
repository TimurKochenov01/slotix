"""Visibility of optional references is independent of sidebar placement."""
from .modules import CORE, core_enabled, module_rows

LINKS={'client':'clients','staff':'staff','order':'workorders','product':'inventory','service':'services'}
MODES={'off':'Без клиентов','manual':'Простой ввод','base':'Клиентская база'}

def enabled(b,key):
    if not b:return False
    if key in CORE:return core_enabled(b,key)
    return any(x['key']==key and x['selected'] and x['ready'] for x in module_rows(b))

def mode(b):
    if enabled(b,'clients'):return 'base'
    return 'manual' if b and b.module_preferences.get('_manual_clients') else 'off'

def linked_fields(b,fields):
    cache={}
    for f in fields:
        key=LINKS.get(f.kind)
        if key and key not in cache:cache[key]=enabled(b,key)
        if key and not cache[key]:continue
        if f.kind=='relation' and (not f.relation_section or f.relation_section.archived or not b.module_preferences.get(f.relation_section.nav_key,True)):continue
        yield f

def visible(b,module,key):
    return b.module_preferences.get('_layouts',{}).get(module,{}).get('fields',{}).get(key,{}).get('visible',True)

def contact(b,module):
    key='new_client' if module=='workorders' else 'new_client_name'
    return mode(b)!='off' and visible(b,module,key)
