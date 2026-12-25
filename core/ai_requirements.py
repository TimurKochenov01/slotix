"""Server-owned prerequisites for supported assistant tools."""
from .ai_configuration import catalog
from .modules import CATALOG

DEPENDENCIES = {'online': ('bookings','clients','services','staff'),
                'inventory.suppliers':('inventory','stockdocs'), 'inventory.consumption':('inventory','services','services.materials'),
                'staff.commissions':('staff','payroll','payroll.percent'), 'online.deposit':('online','bookings.deposit'),
                'groups': ('staff','clients'), 'sales': ('inventory',), 'outlets':('inventory',),'stockdocs': ('inventory',),
                'hourly': ('rooms',), 'services.materials': ('services','inventory'),
                'notify_hour': ('bookings',), 'notify_day': ('bookings',),
                'completed_work': ('workorders',), 'passes':('clients',), 'vehicles':('clients',),
                'loyalty':('clients',),'payroll':('staff',),'orders':('vehicles','clients'),
                'visits.materials':('visits','inventory'),'projects':('workorders',),
                'visits':('workorders',),'hourly.reservations':('hourly','rooms')}

class ModuleRequired(ValueError):
    def __init__(self, keys):
        self.keys = tuple(keys)
        super().__init__('Необходимо подключить функции CRM.')

def missing(b, keys):
    items = catalog(b)
    result = []
    seen = set()
    def visit(k):
        if k in seen: return
        seen.add(k)
        if k not in items or not items[k]['ready']:
            raise ValueError('Функция пока недоступна: '+items.get(k,{}).get('label',k))
        for dep in DEPENDENCIES.get(k, (k.split('.')[0],) if '.' in k else ()):
            visit(dep)
        if not items[k]['enabled']: result.append(k)
    for k in keys: visit(k)
    return result

def require(b, *keys):
    keys = missing(b, keys)
    if keys: raise ModuleRequired(keys)

def action_keys(action, args):
    from .ai_tools import SPECS
    if action in ('records','record_create','record_update','record_delete'):
        spec = SPECS.get(args.get('entity'))
        return (spec[0],) if spec else ()
    if action.startswith('stockdoc_') or action.startswith('supplier_'): return ('stockdocs',)
    if action.startswith('group_'):
        return ('groups',) + (('rooms',) if args.get('room_id') else ()) + (('passes',) if args.get('subscription_id') else ())
    if action.startswith('staff_schedule_'): return ('staff.schedules',)
    if action == 'staff_services': return ('staff','services')
    if action == 'booking_slots': return ('bookings','staff','services')
    if action == 'booking_create': return ('bookings',)+tuple(k for k,f in [('clients','client_id'),('services','service_id'),('staff','staff_id')] if args.get(f))
    if action.startswith('booking_') or action == 'schedule_report': return ('bookings',)
    if action.startswith('sale_') or action == 'client_sale_pay': return ('sales',)
    if action in ('stock_move','stock_list','product_report','stock_batch'): return ('inventory',)
    if action in ('finance_report','expense_add'): return ('finance',)
    if action in ('orders_list','order_add','order_update'): return ('workorders',)
    if action in ('clients_list','client_add'): return ('clients',)
    return ()

def explanation(b, keys):
    items = catalog(b)
    return '\n'.join('• '+items[k]['label']+': '+(CATALOG[k][1] if k in CATALOG else 'необходимая настройка для этой операции.') for k in keys)
