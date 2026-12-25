from datetime import timedelta
from django.urls import reverse
from django.utils import timezone
from django.db.models import Count
from django.db.models.functions import TruncDate
from .navigation import available,selected_keys,home_keys,ICONS

PATHS={
'home':'M3 10l9-7 9 7v10h-6v-7H9v7H3z',
'finance':'M3 20V4M3 20h18M7 15l5-6 4 3 5-8',
'clients':'M15 21v-2a5 5 0 0 0-5-5H8a5 5 0 0 0-5 5v2M9 10a4 4 0 1 0 0-8 4 4 0 1 0 0 8M17 3a4 4 0 0 1 0 7M18 14q4 1 4 7',
'staff':'M12 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10M4 22a8 7 0 0 1 16 0',
'sales':'M2 4h3l3 12h10l3-9H6M10 20h.1M18 20h.1',
'stockdocs':'M5 3h10l4 4v14H5zM9 11h6M9 15h4M14 3v5h5',
'outlets':'M2 20h20M4 20V4h10v16M14 9h6v11M8 8h2M8 12h2M8 16h2',
'custom_tasks':'M4 4h16v16H4zM8 12l3 3 6-7',
'groups':'M3 21v-2a5 5 0 0 1 5-5h8a5 5 0 0 1 5 5v2M12 10a4 4 0 1 0 0-8 4 4 0 0 0 0 8M20 5v5M3 5v5',
'projects':'M2 6h7l2 2h11v12H2zM2 6V4h7l2 2',
'rooms':'M4 21h16M6 21V3h12v18M14 12h.2',
'hourly':'M12 3a9 9 0 1 0 .01 0M12 7v5l4 2',
'passes':'M3 5h18v14H3zM3 10h18M7 15h4',
'payroll':'M3 7h17v13H3zM3 7l13-4v4M20 11h-6v5h6',
'loyalty':'M12 21L3 12C-2 5 7 0 12 7 17 0 26 5 21 12Z',
'visits':'M12 22S4 14 4 9a8 8 0 0 1 16 0c0 5-8 13-8 13M12 6a3 3 0 1 0 .01 0',
'vehicles':'M3 18V10l3-6h12l3 6v8H3zM3 10h18M6 14h2M16 14h2M5 18v2M19 18v2',
'orders':'M4 5h16v16H4zM9 3h6v4H9zM8 13l3 3 5-5',
'settings':'M3 6h5m4 0h9M3 12h11m4 0h3M3 18h5m4 0h9M8 4v4M16 10v4M10 16v4',
'constructor':'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM17.5 14v7M14 17.5h7',
'appearance':'M12 3a9 9 0 1 0 0 18c4 0-1-6 4-6h2c6 0 3-12-6-12M7 10h.1M11 7h.1M16 8h.1',
'ai':'M10 3C9 10 8 11 2 12c6 1 7 2 8 9 1-7 2-8 8-9-6-1-7-2-8-9M19 2v6M16 5h6',
'other':'M3 4h18v16H3zM3 10h18M10 10v10'}
NAMES=dict(inventory='stock',finance='analytics',staff='staff_list',orders='repair_orders',stockdocs='stock_documents',constructor='constructor_home',appearance='appearance_settings',ai='ai_chat',modules='module_settings')
def link(k):
    if k in ('home','clients','bookings','services','settings'): return '/#'+k
    if k=='hourly':return reverse('rentals')
    if k in ('sales','vehicles','rooms','projects','passes'): return reverse('extended_module',args=[k])
    if k.startswith('custom_') and k!='custom_tasks': return reverse('custom_section',args=[k])
    return reverse(NAMES.get(k,k))

def shell(b):
    options={k:label for k,label,_ in available(b)}
    pins=selected_keys(b)
    def item(k,label=None):
        return dict(key=k,label=label or options[k],url=link(k),path=PATHS.get(k,ICONS.get(k,PATHS['other'])))
    main=item('home','Главная')
    saved=[item(k) for k in pins if k in options]
    groups=[('Избранное',[main]+saved)]
    prefs=b.module_preferences or {}
    hidden=set(prefs.get('_side_hidden',[]))
    rest=[k for k in options if k not in pins and k not in hidden]
    first=[k for k in prefs.get('_side_order',[]) if k in rest]
    if first:
        groups.append(('Боковое меню',[item(k) for k in first]))
        rest=[k for k in rest if k not in first]
    tags={s.nav_key:s.template_key.split(':')[-1] for s in b.custom_sections.filter(archived=False)}
    links=(b.module_preferences or {}).get('_links',{})
    for name,keys in [
        ('Клиенты и записи','clients bookings services groups passes loyalty leads support'),
        ('Аренда','rooms hourly'),
        ('Заказы и задачи','workorders completed_work visits projects custom_tasks vehicles orders delivery jobs documents estimate order task'),
        ('Товары и склад','inventory sales stockdocs outlets sale production purchase assets'),
        ('Финансы','finance payroll recurring expense'),
        ('Команда','staff time')]:
        rows=[item(k) for k in rest if links.get(k,{}).get('mode') in keys.split() or tags.get(k,k) in keys.split()]
        if rows: groups.append((name,rows))
        rest=[k for k in rest if k not in {i['key'] for i in rows}]
    if rest: groups.append(('Мои разделы',[item(k) for k in rest]))
    settings=item('modules','Настройки CRM')
    settings['path']=PATHS['settings']
    groups.append(('Управление',[settings]))
    return dict(space=b,control_layout=prefs.get("_appearance",{}),menu_groups=groups,dock=[main]+saved,shortcuts=[item(k) for k in home_keys(b)],assistant=item('ai','Slotix AI'),primary=options)

def week(b):
    from .models import Booking
    today=timezone.localdate()
    start=today-timedelta(days=6)
    counts=dict(Booking.objects.filter(business=b,start__date__range=(start,today)).exclude(status='cancelled').annotate(d=TruncDate('start')).values('d').annotate(n=Count('pk')).values_list('d','n'))
    top=max(counts.values(),default=1)
    return [(d,counts.get(d,0),round(100*counts.get(d,0)/top)) for d in (start+timedelta(days=i) for i in range(7))]
