from .modules import module_rows, core_enabled, CATALOG
from .industry import LABELS

ICONS = {'completed_work':'M4 12l5 5L20 6','workorders':'M5 4h14v16H5z M8 9h8 M8 13h8','home':'M3 10l9-7 9 7v11h-6v-7H9v7H3z','bookings':'M4 5h16v16H4z M8 3v4 M16 3v4 M4 10h16','clients':'M4 21v-4a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v4 M12 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8','services':'M12 3l9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5','inventory':'M3 9l9-6 9 6v12H3z M7 21v-8h10v8','staff':'M4 21v-4a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v4 M12 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8','finance':'M3 6h18v14H3z M3 10h18 M16 15h2','settings':'M4 12h2 M11 12h2 M18 12h2'}

def all_choices(business):
    labels = LABELS.get(business.business_type, LABELS['solo'])
    names = {'bookings': labels['bookings'], 'clients': 'Клиенты', 'services': labels['services'], 'finance': 'Финансы', 'workorders': 'Заказы', 'staff': labels['staff'], 'inventory': 'Склад', 'completed_work': 'Работы'}
    names.update({k: CATALOG[k][0] for k in ("outlets","stockdocs","custom_tasks","sales","vehicles","rooms","projects","passes","hourly","payroll","groups","orders","loyalty","visits")})
    if business.pk: names.update({s.nav_key:s.name for s in business.custom_sections.filter(archived=False).order_by('pk')})
    for key,style in (business.module_preferences or {}).get("_layouts",{}).items():
        if key in names:names[key]=style.get("label") or names[key]
    return [(k, v, ICONS.get(k, ICONS["workorders"])) for k, v in names.items()]


def available(business):
    rows = {r['key']: r['selected'] and r['ready'] for r in module_rows(business)}
    rows.update({k: core_enabled(business, k) for k in ('bookings','clients','services','finance')})
    rows['completed_work'] = rows.get('workorders') and (business.module_preferences or {}).get('completed_work', False)
    return [row for row in all_choices(business) if rows.get(row[0])]

def selected_keys(business):
    keys = [k for k,_,_ in available(business)]
    stored = (business.module_preferences or {}).get('_navigation')
    if not isinstance(stored,list):
        stored = ['workorders','bookings','clients'] + [k for k in ('inventory','staff') if k in keys] + ['services','finance']
    if 'workorders' in keys and 'bookings' not in keys and 'workorders' not in stored and 'bookings' in stored:
        stored = ['workorders' if k == 'bookings' else k for k in stored]
    return list(dict.fromkeys(k for k in stored if isinstance(k,str) and k in keys))[:4]

def navigation(business, base=None):
    options = {k:(k,label,path) for k,label,path in available(business)}
    return [('home','Главная',ICONS['home'])]+[options[k] for k in selected_keys(business)]+[('settings','Ещё',ICONS['settings'])], module_rows(business)


def home_keys(business):
    pinned = set(selected_keys(business))
    keys = [k for k, _, _ in available(business) if k not in pinned]
    stored = (business.module_preferences or {}).get('_home_navigation')
    if not isinstance(stored, list):
        return []
    return list(dict.fromkeys(k for k in stored if isinstance(k, str) and k in keys))


def home_choices(business):
    options = {r[0]: r for r in available(business)}
    return [options[k] for k in home_keys(business)]
