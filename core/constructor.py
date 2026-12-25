"""Validated business-scoped custom tables, used equally by views and AI."""
import ast
import operator
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import PurePath
from django import forms
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from . import models as m

LIMIT_SECTIONS=80
LIMIT_FIELDS=40
LIMIT_RECORDS=5000
FILE_LIMIT=2*1024*1024
NUMERIC={'number','money'}
LINKS={'client':m.Client,'staff':m.Staff,'product':m.StockProduct,'order':m.WorkOrder}
CODE=re.compile(r'^[a-z][a-z0-9_]{0,31}$')


def lock(business):
    m.Business.objects.filter(pk=business.pk).update(name=F('name'))
    b=m.Business.objects.select_for_update().get(pk=business.pk,owner_id=business.owner_id)
    if not b.setup_completed or not b.access_active:
        raise ValueError('Изменения недоступны: проверьте доступ к CRM.')
    return b


def section_for(b,key,*,enabled=True):
    key=str(key)
    if key.startswith('custom_'): key=key[7:]
    if not key.isascii() or not key.isdigit(): raise ValueError('Некорректный ID раздела.')
    section=m.CustomSection.objects.filter(business=b,pk=key,archived=False).first()
    if not section: raise ValueError('Раздел не найден в текущей CRM.')
    if enabled and not (b.module_preferences or {}).get(section.nav_key,True): raise ValueError('Раздел выключен в настройках CRM.')
    return section


def audit(section,action,record=None,detail=''):
    m.CustomAudit.objects.create(section=section,record=record,action=action,detail=str(detail)[:300])


def clean_text(value,length,required=True):
    if not isinstance(value,str): raise ValueError('Ожидается текст.')
    v=value.strip()
    if len(v)>length or (not v and required): raise ValueError(f'Введите текст длиной до {length} символов.')
    return v


def place_on_home(b,keys):
    prefs=dict(b.module_preferences or {})
    from .navigation import selected_keys
    nav=selected_keys(b)
    existing=prefs.get('_home_navigation',[])
    if not isinstance(existing,list): existing=[]
    prefs['_home_navigation']=list(dict.fromkeys(existing+[k for k in keys if k not in nav]))
    for k in keys: prefs[k]=True
    b.module_preferences=prefs
    b.save(update_fields=['module_preferences'])


@transaction.atomic
def create_section(b,name,description='',statuses=None,template_key='',pin=True):
    b=lock(b)
    name=clean_text(name,80); description=clean_text(description,300,False)
    if m.CustomSection.objects.filter(business=b,name__iexact=name,archived=False).exists(): raise ValueError('Раздел с таким названием уже существует.')
    if b.custom_sections.count()>=LIMIT_SECTIONS: raise ValueError('Достигнут лимит разделов.')
    s=m.CustomSection.objects.create(business=b,name=name,description=description,template_key=template_key)
    statuses=['Новый','В работе','Завершён'] if statuses is None else statuses
    if not isinstance(statuses,list) or not 1<=len(statuses)<=20: raise ValueError('Нужно от 1 до 20 статусов.')
    names=set()
    for i,value in enumerate(statuses):
        closed=False
        if isinstance(value,dict) and set(value)<= {'name','closed'}:
            closed=value.get('closed',False); value=value.get('name')
            if type(closed) is not bool: raise ValueError('Некорректный признак завершения.')
        name=clean_text(value,60)
        if name.casefold() in names: raise ValueError('Статусы не должны повторяться.')
        names.add(name.casefold())
        m.CustomStatus.objects.create(section=s,name=name,position=i,stage_key=(template_key[7:]+":"+str(i)) if template_key.startswith("preset:") else "",closed=closed or (isinstance(statuses[i],str) and name.casefold() in ('завершён','завершен','закрыт','выполнен')))
    if pin: place_on_home(b,[s.nav_key])
    audit(s,'section_create')
    return s


OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
def formula_tree(expression,allowed):
    if not expression or len(expression)>180: raise ValueError('Введите формулу до 180 символов.')
    try: tree=ast.parse(expression,mode='eval')
    except (SyntaxError,ValueError) as exc: raise ValueError('Некорректная формула.') from exc
    if len(list(ast.walk(tree)))>50: raise ValueError('Формула слишком сложная.')
    def check(n):
        if isinstance(n,ast.Expression): check(n.body)
        elif isinstance(n,ast.BinOp) and type(n.op) in OPS: check(n.left); check(n.right)
        elif isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.UAdd,ast.USub)): check(n.operand)
        elif isinstance(n,ast.Name) and n.id in allowed: pass
        elif isinstance(n,ast.Constant) and type(n.value) in (int,float):
            d=Decimal(str(n.value))
            if not d.is_finite() or abs(d)>Decimal('1000000000000'): raise ValueError('Константа слишком велика.')
        else: raise ValueError('Разрешены коды числовых полей, числа, + − * / и скобки.')
    check(tree)
    return tree


def formula_value(field,values,fields):
    try:
        tree=formula_tree(field.expression,{f.code for f in fields if f.kind in NUMERIC})
        def calc(n):
            if isinstance(n,ast.Expression): return calc(n.body)
            if isinstance(n,ast.Name):
                if values.get(n.id) is None or values.get(n.id)=='': raise ValueError
                return Decimal(str(values[n.id]))
            if isinstance(n,ast.Constant): return Decimal(str(n.value))
            if isinstance(n,ast.UnaryOp): return -calc(n.operand) if isinstance(n.op,ast.USub) else calc(n.operand)
            return OPS[type(n.op)](calc(n.left),calc(n.right))
        v=calc(tree)
        if not v.is_finite() or abs(v)>Decimal('999999999999.99'): return None
        return v.quantize(Decimal('.01'))
    except (ArithmeticError,ValueError,InvalidOperation,KeyError): return None


@transaction.atomic
def create_field(b,section,*,name,code,kind,required=False,visible=True,options=None,relation=None,expression=''):
    b=lock(b); section=section_for(b,section.pk,enabled=False)
    name=clean_text(name,80)
    if not isinstance(code,str) or not CODE.fullmatch(code): raise ValueError('Код: латинские буквы, цифры и подчёркивания, с буквы; до 32 символов.')
    if kind not in dict(m.CUSTOM_FIELD_TYPES): raise ValueError('Неизвестный тип поля.')
    if type(required) is not bool or type(visible) is not bool: raise ValueError('Некорректный признак поля.')
    if section.fields.count()>=LIMIT_FIELDS or section.fields.filter(code=code).exists(): raise ValueError('Код уже занят или достигнут лимит полей.')
    if section.fields.filter(name__iexact=name,archived=False).exists(): raise ValueError('Поле с таким названием уже есть.')
    opts=[]
    if kind=='choice':
        if not isinstance(options,list) or not 1<=len(options)<=30: raise ValueError('Укажите 1–30 вариантов списка.')
        opts=[clean_text(x,80) for x in options]
        if len({x.casefold() for x in opts})!=len(opts): raise ValueError('Варианты не должны повторяться.')
    related=None
    if kind=='relation':
        related=section_for(b,relation.pk if isinstance(relation,m.CustomSection) else relation,enabled=False)
        if related.pk==section.pk: raise ValueError('Выберите другой раздел.')
    if kind=='formula':
        formula_tree(expression,{f.code for f in section.fields.filter(archived=False,kind__in=NUMERIC)})
        required=False
    else: expression=''
    obj=m.CustomField.objects.create(section=section,name=name,code=code,kind=kind,required=required,visible=visible,position=section.fields.count(),options=opts,relation_section=related,expression=expression)
    audit(section,'field_create',detail=f'{name} ({code})')
    return obj


def field_queryset(b,f,old=None):
    if f.kind in LINKS:
        qs=LINKS[f.kind].objects.filter(business=b)
        if f.kind=='staff': qs=qs.filter(Q(active=True)|Q(pk=old))
        return qs.order_by('pk')
    if f.kind=='relation' and f.relation_section_id:
        return m.CustomRecord.objects.filter(section=f.relation_section,section__business=b).filter(Q(archived=False)|Q(pk=old)).order_by('title','pk')
    return m.CustomRecord.objects.none()


def make_field(b,f,old=None,attachment=False):
    kw=dict(label=f.name,required=f.required)
    if f.kind=='text': return forms.CharField(max_length=250,**kw)
    if f.kind=='long_text': return forms.CharField(max_length=3000,widget=forms.Textarea(attrs={'rows':3}),**kw)
    if f.kind in NUMERIC: return forms.DecimalField(max_digits=14,decimal_places=2,**kw)
    if f.kind=='date': return forms.DateField(widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'),**kw)
    if f.kind=='datetime': return forms.DateTimeField(widget=forms.DateTimeInput(attrs={'type':'datetime-local'},format='%Y-%m-%dT%H:%M'),**kw)
    if f.kind=='boolean': return forms.ChoiceField(choices=[('','—'),('yes','Да'),('no','Нет')],**kw)
    if f.kind=='choice':
        options=list(f.options)
        if old and old not in options: options.append(old)
        return forms.ChoiceField(choices=[('','—')]+[(v,v) for v in options],**kw)
    if f.kind in LINKS or f.kind=='relation':
        field=forms.ModelChoiceField(queryset=field_queryset(b,f,old),**kw)
        field.label_from_instance=lambda o: (o.title if hasattr(o,'title') else str(o))
        return field
    if f.kind=='file':
        return forms.FileField(label=f.name+' (до 2 МБ)',required=f.required and not attachment)
    raise ValueError('Тип поля недоступен.')


class RecordForm(forms.Form):
    title=forms.CharField(label='Название',max_length=160)
    status=forms.ModelChoiceField(label='Статус',queryset=m.CustomStatus.objects.none(),required=False)
    due=forms.DateField(label='Срок',required=False,widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'))

    def __init__(self,*args,business,section,record=None,include_files=True,**kwargs):
        super().__init__(*args,**kwargs)
        self.section=section; self.record=record; self.business=business
        self.definitions=list(section.fields.filter(archived=False).select_related('relation_section'))
        from .adaptive import linked_fields
        self.definitions=list(linked_fields(business,self.definitions))
        if section.template_key.startswith('preset:'):
            self.definitions=[f for f in self.definitions if f.visible]

        self.existing_files=set(record.attachments.values_list('field_id',flat=True)) if record else set()
        self.fields['status'].queryset=section.statuses.filter(Q(archived=False)|Q(pk=record.status_id if record else None))
        if record:
            self.initial.update(title=record.title,status=record.status_id,due=record.due)
        else:
            self.initial['status']=self.fields['status'].queryset.first()
        for f in self.definitions:
            if f.kind=='formula' or (f.kind=='file' and not include_files): continue
            old=record.values.get(f.code) if record else None
            self.fields['v_'+f.code]=make_field(business,f,old,f.pk in self.existing_files)
            if f.kind=='boolean': old='yes' if old is True else 'no' if old is False else ''
            if f.kind=='datetime' and old:
                try: old=timezone.localtime(forms.DateTimeField().clean(old))
                except forms.ValidationError: pass
            if f.kind!='file': self.initial['v_'+f.code]=old

    def clean(self):
        d=super().clean()
        for f in self.definitions:
            file=d.get('v_'+f.code)
            if f.kind=='file' and file and file.size>FILE_LIMIT: self.add_error('v_'+f.code,'Файл больше 2 МБ.')
        return d


def stored(f,value):
    if value is None or value=='': return None
    if f.kind in LINKS or f.kind=='relation': return value.pk
    if f.kind=='boolean': return value=='yes'
    if f.kind in NUMERIC: return str(value)
    if f.kind in ('date','datetime'): return value.isoformat()
    return value


def task_rules(record,event):
    from .operations import automate
    automate(record,event)
    for rule in record.section.rules.filter(active=True,event=event):
        if event=='status' and rule.status_id!=record.status_id: continue
        m.CustomTask.objects.create(business=record.section.business,record=record,rule=rule,title=rule.task_title,
            due=timezone.localdate()+timedelta(days=rule.due_days))
        audit(record.section,'automation',record,rule.name)


@transaction.atomic
def persist_record(b,section,data,files=None,record_id=None,include_files=True):
    b=lock(b); section=section_for(b,section.pk)
    obj=None
    if record_id:
        obj=section.records.select_for_update().filter(pk=record_id,archived=False).first()
        if not obj: raise ValueError('Запись не найдена.')
    elif section.records.count()>=LIMIT_RECORDS: raise ValueError('Достигнут лимит записей в разделе.')
    form=RecordForm(data,files,business=b,section=section,record=obj,include_files=include_files)
    if not form.is_valid(): raise ValueError('; '.join(f'{form.fields[k].label if k in form.fields else ""}: {e}' for k,errors in form.errors.items() for e in errors))
    d=form.cleaned_data
    created=obj is None
    old_status=obj.status_id if obj else None
    if not obj: obj=m.CustomRecord(section=section)
    obj.title=d['title']; obj.status=d['status']; obj.due=d['due']
    values=dict(obj.values)
    for f in form.definitions:
        if f.kind in ('file','formula'): continue
        values[f.code]=stored(f,d.get('v_'+f.code))
    obj.values=values; obj.save()
    for f in form.definitions:
        if f.kind!='file': continue
        file=d.get('v_'+f.code)
        if not file:
            if f.required and not obj.attachments.filter(field=f).exists(): raise ValueError(f'Нужен файл «{f.name}».')
            continue
        blob=file.read(FILE_LIMIT+1)
        if len(blob)>FILE_LIMIT: raise ValueError('Файл слишком большой.')
        filename=PurePath(file.name.replace('\\','/')).name[:180] or 'attachment'
        m.CustomAttachment.objects.update_or_create(record=obj,field=f,defaults={'filename':filename,'content':blob,'size':len(blob)})
    audit(section,'record_create' if created else 'record_update',obj,obj.title)
    if created: task_rules(obj,'create')
    elif old_status!=obj.status_id: task_rules(obj,'status')
    return obj


def display_value(f,record,fields,lookup=None):
    raw=record.values.get(f.code)
    if f.kind=='formula':
        v=formula_value(f,record.values,fields)
        return '' if v is None else str(v)
    if f.kind=='file':
        return ''
    if raw is None: return ''
    if f.kind=='boolean': return 'Да' if raw else 'Нет'
    if f.kind in LINKS or f.kind=='relation':
        obj=lookup.get(f.pk,{}).get(raw) if lookup is not None else field_queryset(record.section.business,f,raw).filter(pk=raw).first()
        if isinstance(obj,str): return obj
        return (obj.title if hasattr(obj,'title') else str(obj)) if obj else f'Недоступная запись №{raw}'
    return str(raw)


def link_labels(b,fields,records):
    output={}
    for f in fields:
        if f.kind not in LINKS and f.kind!='relation': continue
        ids={r.values.get(f.code) for r in records if isinstance(r.values.get(f.code),int)}
        if f.kind in LINKS: qs=LINKS[f.kind].objects.filter(business=b,pk__in=ids)
        elif f.relation_section_id: qs=m.CustomRecord.objects.filter(section_id=f.relation_section_id,section__business=b,pk__in=ids)
        else: qs=m.CustomRecord.objects.none()
        output[f.pk]={o.pk:o.title if hasattr(o,'title') else str(o) for o in qs}
    return output


def dashboard_cards(b):
    prefs=b.module_preferences or {}
    configured=prefs.get('_custom_dashboard',{})
    if not isinstance(configured,dict): return []
    cards=[]
    for section in b.custom_sections.filter(archived=False):
        key=section.nav_key
        if not prefs.get(key,True) or not configured.get(key): continue
        records=section.records.filter(archived=False)
        metric=configured[key]
        if metric=='count': cards.append(dict(key=key,name=section.name,label='Количество записей',value=records.count()));continue
        fields=list(section.fields.filter(archived=False))
        f=next((field for field in fields if field.code==metric and field.kind in NUMERIC|{'formula'}),None)
        if not f: continue
        vals=[display_value(f,r,fields) for r in records[:LIMIT_RECORDS]]
        cards.append(dict(key=key,name=section.name,label=f.name,value=sum((Decimal(v) for v in vals if v),Decimal(0))))
    return cards
