from uuid import uuid4
from .operations import ACTIONS,perform,validate,fields
from .models import Outlet,Operation,BinBalance
from .ai_requirements import require

def describe(b,args):
    if set(args)-{'action','record_id','values'}: raise ValueError('Уточните параметры операции.')
    a=args.get('action')
    raw=args.get('values',{})
    if a not in ACTIONS or not isinstance(raw,dict) or set(raw)-set(ACTIONS[a][1].split()): raise ValueError('Уточните поля операции.')
    r,d=validate(b,a,raw,args.get('record_id'))
    labels=fields(b,a).fields
    lines=[ACTIONS[a][0]+(' · '+r.title if r else '')]
    for k,v in d.items():
        lines.append(labels[k].label+' — '+str(v if v is not None else ('Основной склад' if k in ('source','target') else '—')))
    if a=='sell': lines.append('Итого к оплате '+str(d['product'].retail_price*d['quantity'])+' ₽')
    if a=='cycle': lines.append('Будут созданы заказы за все наступившие даты с начала периода.')
    return '\n'.join(lines)

def run(b,action,args):
    if action=='outlet_list':
        require(b,'outlets','inventory')
        rows=[dict(id=o.pk,name=o.name,note=o.address) for o in Outlet.objects.filter(business=b)]
        for x in BinBalance.objects.filter(outlet__business=b,product__business=b).select_related('product','outlet'):
            rows.append(dict(name=x.product.name,quantity=x.quantity,note=x.outlet.name))
        return dict(rows=rows,count=len(rows))
    describe(b,args)
    op=perform(b,args['action'],args.get('values',{}),uuid4(),args.get('record_id'))
    return dict(id=op.pk,name=op.title,note='Заказ №'+str(op.order_id) if op.order_id else 'Сохранено')
