from . import op_excel
import csv
import io
from decimal import Decimal
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Q
from django.http import Http404, HttpResponse, FileResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods
from . import models as m
from .constructor import (lock,section_for,create_section,create_field,RecordForm,persist_record,
                          audit,place_on_home,display_value,link_labels,formula_value,formula_tree,
                          NUMERIC,LINKS,clean_text,LIMIT_RECORDS,task_rules)
from .business_presets import PRESETS,apply_preset,TABLES,install_table
from .workspaces import active_business


from . import bridges

def scoped(request):
    b=active_business(request)
    if not b or not b.setup_completed: raise Http404
    return b


def section_or_404(b,key,enabled=True):
    try: return section_for(b,key,enabled=enabled)
    except ValueError: raise Http404


def errors(form):
    return '; '.join(str(e) for es in form.errors.values() for e in es)


class SectionForm(forms.Form):
    name=forms.CharField(label='Название раздела',max_length=80)
    description=forms.CharField(label='Описание',max_length=300,required=False)


class FieldForm(forms.Form):
    name=forms.CharField(label='Название',max_length=80)
    code=forms.RegexField(r'^[a-z][a-z0-9_]{0,31}$',label='Код (латиница)',max_length=32)
    kind=forms.ChoiceField(label='Тип',choices=m.CUSTOM_FIELD_TYPES)
    required=forms.BooleanField(label='Обязательное поле',required=False)
    visible=forms.BooleanField(label='Показывать в таблице',required=False,initial=True)
    options=forms.CharField(label='Варианты списка (по одному на строке)',required=False,widget=forms.Textarea(attrs={'rows':3}))
    relation=forms.ModelChoiceField(label='Связанный раздел',required=False,queryset=m.CustomSection.objects.none())
    expression=forms.CharField(label='Формула (например quantity * price)',required=False,max_length=180)
    def __init__(self,*args,section,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['relation'].queryset=m.CustomSection.objects.filter(business=section.business,archived=False).exclude(pk=section.pk)


class StatusForm(forms.Form):
    name=forms.CharField(label='Название статуса',max_length=60)
    closed=forms.BooleanField(label='Закрывает запись',required=False)


class RuleForm(forms.Form):
    name=forms.CharField(label='Название правила',max_length=80)
    event=forms.ChoiceField(label='Когда',choices=m.CustomRule._meta.get_field('event').choices)
    status=forms.ModelChoiceField(label='При переходе в статус',queryset=m.CustomStatus.objects.none(),required=False)
    task_title=forms.CharField(label='Создать задачу',max_length=160)
    due_days=forms.IntegerField(label='Срок через (дней)',min_value=0,max_value=365,initial=0)
    def __init__(self,*args,section,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['status'].queryset=section.statuses.filter(archived=False)
    def clean(self):
        d=super().clean()
        if d.get('event')=='status' and not d.get('status'): raise forms.ValidationError('Выберите статус.')
        return d


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def constructor_home(request):
    b=scoped(request); error=''
    action=request.POST.get('action')
    form=SectionForm(request.POST if action=='create' else None)
    if request.method=='POST':
        try:
            with transaction.atomic():
                b=lock(b)
                if action=='create':
                    if not form.is_valid(): raise ValueError(errors(form))
                    s=create_section(b,**form.cleaned_data)
                    return redirect('custom_schema',key=s.nav_key)
                if action=='table':
                    section=install_table(b,request.POST.get('table'))
                    return redirect('custom_section',key=section.nav_key)
                if action=='preset':
                    apply_preset(b,request.POST.get('preset'))
                    return redirect('constructor_home')
                if action in ('archive','restore'):
                    section=get_object_or_404(m.CustomSection,business=b,pk=request.POST.get('section'))
                    section.archived=action=='archive'; section.save(update_fields=['archived'])
                    audit(section,action)
                    if action=='restore': place_on_home(b,[section.nav_key])
                    return redirect('constructor_home')
                raise ValueError('Неизвестная операция.')
        except (ValueError,IntegrityError) as exc: error=str(exc)
    return render(request,'constructor_home.html',dict(business=b,form=form,sections=b.custom_sections.all().order_by('archived','pk'),presets=PRESETS,tables=TABLES,error=error))


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def schema(request,key):
    b=scoped(request); s=section_or_404(b,key,False); error=''
    action=request.POST.get('action')
    section_form=SectionForm(request.POST if action=='rename' else None,initial={'name':s.name,'description':s.description})
    field_form=FieldForm(request.POST if action=='field_add' else None,section=s)
    status_form=StatusForm(request.POST if action=='status_add' else None)
    rule_form=RuleForm(request.POST if action=='rule_add' else None,section=s)
    if request.method=='POST':
        try:
            with transaction.atomic():
                b=lock(b); s=section_for(b,key,enabled=False)
                if action=='bridge': bridges.configure(b,s,request.POST)
                elif action=='rename':
                    if not section_form.is_valid(): raise ValueError(errors(section_form))
                    d=section_form.cleaned_data
                    if m.CustomSection.objects.filter(business=b,name__iexact=d['name'],archived=False).exclude(pk=s.pk).exists(): raise ValueError('Название занято.')
                    s.name=d['name']; s.description=d['description']; s.save(update_fields=['name','description'])
                elif action=='dashboard':
                    metric=request.POST.get('metric','')
                    if metric not in ('','count') and not s.fields.filter(code=metric,kind__in=NUMERIC|{'formula'},archived=False).exists(): raise ValueError('Недопустимый показатель.')
                    prefs=dict(b.module_preferences or {}); metrics=dict(prefs.get('_custom_dashboard',{}))
                    if metric: metrics[s.nav_key]=metric
                    else: metrics.pop(s.nav_key,None)
                    prefs['_custom_dashboard']=metrics;b.module_preferences=prefs;b.save(update_fields=['module_preferences'])
                elif action=='field_add':
                    if not field_form.is_valid(): raise ValueError(errors(field_form))
                    d=field_form.cleaned_data; d['options']=[v.strip() for v in d['options'].splitlines() if v.strip()]
                    create_field(b,s,**d)
                elif action in ('field_edit','field_archive','field_restore','field_up','field_down'):
                    f=get_object_or_404(s.fields,pk=request.POST.get('pk'))
                    if action=='field_archive':
                        from .business_presets import TABLES
                        if s.template_key.startswith('preset:') and f.code in {x['code'] for x in TABLES.get(s.template_key[7:],{}).get('fields',[])}:
                            raise ValueError('Системное поле можно скрыть в разделе «Разделы и поля».')
                    if action=='field_edit':
                        name=clean_text(request.POST.get('name'),80)
                        if s.fields.filter(name__iexact=name,archived=False).exclude(pk=f.pk).exists(): raise ValueError('Название поля занято.')
                        f.name=name; f.required=request.POST.get('required')=='1' and f.kind!='formula'; f.visible=request.POST.get('visible')=='1'
                        if f.kind=='formula':
                            expr=request.POST.get('expression','')
                            formula_tree(expr,{x.code for x in s.fields.filter(kind__in=NUMERIC,archived=False)})
                            f.expression=expr
                        if f.kind=='choice':
                            opts=[clean_text(x,80) for x in request.POST.get('options','').splitlines() if x.strip()]
                            if not 1<=len(opts)<=30 or len({x.casefold() for x in opts})!=len(opts): raise ValueError('Укажите 1–30 неповторяющихся вариантов.')
                            f.options=opts
                        f.save()
                    elif action in ('field_archive','field_restore'):
                        if action=='field_archive' and s.fields.filter(kind='formula',archived=False).exclude(pk=f.pk).exists() and f.kind in NUMERIC:
                            # Refuse to hide a dependency of any active formula.
                            import ast
                            if any(f.code in {n.id for n in ast.walk(ast.parse(x.expression,mode='eval')) if isinstance(n,ast.Name)} for x in s.fields.filter(kind='formula',archived=False)): raise ValueError('Поле используется в формуле.')
                        f.archived=action=='field_archive'; f.save(update_fields=['archived'])
                    else:
                        ordered=list(s.fields.order_by('position','pk'))
                        idx=next(i for i,x in enumerate(ordered) if x.pk==f.pk); j=idx+(-1 if action=='field_up' else 1)
                        if 0<=j<len(ordered):
                            ordered[idx],ordered[j]=ordered[j],ordered[idx]
                            for i,item in enumerate(ordered): item.position=i
                            m.CustomField.objects.bulk_update(ordered,['position'])
                elif action=='status_add':
                    if not status_form.is_valid(): raise ValueError(errors(status_form))
                    d=status_form.cleaned_data
                    if s.statuses.count()>=30 or s.statuses.filter(name__iexact=d['name']).exists(): raise ValueError('Статус уже существует или превышен лимит.')
                    m.CustomStatus.objects.create(section=s,position=s.statuses.count(),**d)
                elif action in ('status_edit','status_archive','status_restore','status_up','status_down'):
                    st=get_object_or_404(s.statuses,pk=request.POST.get('pk'))
                    if action=='status_edit':
                        name=clean_text(request.POST.get('name'),60)
                        if s.statuses.filter(name__iexact=name).exclude(pk=st.pk).exists(): raise ValueError('Статус уже существует.')
                        st.name=name; st.closed=request.POST.get('closed')=='1'; st.save(update_fields=['name','closed'])
                    elif action in ('status_archive','status_restore'):
                        st.archived=action=='status_archive'; st.save(update_fields=['archived'])
                    else:
                        ordered=list(s.statuses.order_by('position','pk')); idx=next(i for i,x in enumerate(ordered) if x.pk==st.pk);j=idx+(-1 if action=='status_up' else 1)
                        if 0<=j<len(ordered):
                            ordered[idx],ordered[j]=ordered[j],ordered[idx]
                            for i,item in enumerate(ordered): item.position=i
                            m.CustomStatus.objects.bulk_update(ordered,['position'])
                elif action=='rule_add':
                    if not rule_form.is_valid(): raise ValueError(errors(rule_form))
                    if s.rules.count()>=20: raise ValueError('Достигнут лимит правил.')
                    d=rule_form.cleaned_data
                    if d['event']=='create': d['status']=None
                    m.CustomRule.objects.create(section=s,**d)
                    place_on_home(b,['custom_tasks'])
                elif action in ('rule_enable','rule_disable'):
                    r=get_object_or_404(s.rules,pk=request.POST.get('pk'))
                    r.active=action=='rule_enable';r.save(update_fields=['active'])
                else: raise ValueError('Неизвестная операция.')
                audit(s,action)
                return redirect('custom_schema',key=s.nav_key)
        except (ValueError,IntegrityError) as exc: error=str(exc)
    return render(request,'constructor_schema.html',dict(business=b,section=s,bridge_form=bridges.mapping(b,s),bridge_modes=bridges.MODES,section_form=section_form,field_form=field_form,status_form=status_form,rule_form=rule_form,
        dashboard_metric=(b.module_preferences or {}).get('_custom_dashboard',{}).get(s.nav_key,''),metric_fields=s.fields.filter(kind__in=NUMERIC|{'formula'},archived=False),fields=s.fields.all(),statuses=s.statuses.all(),rules=s.rules.select_related('status'),error=error))


def filtered_rows(b,s,params):
    from .adaptive import linked_fields
    fields=list(linked_fields(b,s.fields.filter(archived=False).select_related('relation_section')))
    qs=s.records.select_related('status').filter(archived=params.get('archive')=='1')
    status=params.get('status','')
    if status.isdigit(): qs=qs.filter(status_id=status)
    due=params.get('due','')
    today=timezone.localdate()
    if due=='overdue': qs=qs.filter(due__lt=today).filter(Q(status__isnull=True)|Q(status__closed=False))
    elif due=='today': qs=qs.filter(due=today)
    rows=list(qs[:LIMIT_RECORDS])
    lookup=link_labels(b,fields,rows)
    find=params.get('q','').casefold().strip()[:120]
    filter_code=params.get('field','')
    value=params.get('value','').casefold().strip()[:120]
    by_code={f.code:f for f in fields}
    matching=[]
    for r in rows:
        cells={f.code:display_value(f,r,fields,lookup) for f in fields if f.kind!='file'}
        if find and not any(find in x.casefold() for x in [r.title]+list(cells.values())): continue
        if filter_code in by_code and value and value not in cells.get(filter_code,'').casefold(): continue
        matching.append((r,cells))
    sort=params.get('sort','')
    if sort=='title': matching.sort(key=lambda x:x[0].title.casefold())
    elif sort=='due': matching.sort(key=lambda x:(x[0].due is None,x[0].due or today))
    elif sort in by_code:
        f=by_code[sort]
        if f.kind in NUMERIC|{'formula'}:
            matching.sort(key=lambda x:(not bool(x[1].get(sort)),Decimal(x[1][sort]) if x[1].get(sort) else Decimal(0)))
        else: matching.sort(key=lambda x:x[1].get(sort,'').casefold())
    return fields,matching


def csv_safe(value):
    text=str(value or '')
    return "'"+text if text.lstrip().startswith(('=','+','-','@','\t','\r')) else text


def export_csv(section,fields,matching):
    fields=[f for f in fields if f.kind not in ('formula','file')]
    out=io.StringIO(newline='')
    writer=csv.writer(out,delimiter=';')
    writer.writerow(['title','status','due']+[f.code for f in fields])
    for record,cells in matching:
        row=[csv_safe(record.title),csv_safe(record.status.name if record.status else ''),record.due or '']
        for f in fields:
            v=record.values.get(f.code)
            if f.kind=='boolean': v='yes' if v is True else 'no' if v is False else ''
            if v is None: v=''
            row.append(str(v) if f.kind in NUMERIC or f.kind in LINKS or f.kind=='relation' else csv_safe(v))
        writer.writerow(row)
    resp=HttpResponse('\ufeff'+out.getvalue(),content_type='text/csv; charset=utf-8')
    resp['Content-Disposition']=f'attachment; filename="slotix_section_{section.pk}.csv"'
    return resp


@transaction.atomic
def import_csv(b,s,file):
    if not file or file.size>512*1024: raise ValueError('Выберите CSV до 512 КБ.')
    b=lock(b); s=section_for(b,s.pk)
    try:
        content=file.read(512*1024+1).decode('utf-8-sig')
        dialect=csv.Sniffer().sniff(content[:4096],delimiters=';,')
        reader=csv.DictReader(io.StringIO(content),dialect=dialect,strict=True)
        flds={f.code:f for f in s.fields.filter(archived=False).exclude(kind__in=('formula','file'))}
        headers=reader.fieldnames or []
        if 'title' not in headers or len(headers)!=len(set(headers)) or set(headers)-({'title','status','due'}|set(flds)):
            raise ValueError('CSV должен содержать title и только коды действующих полей, status, due.')
        names={st.name.casefold():st.pk for st in s.statuses.filter(archived=False)}
        for n,row in enumerate(reader,1):
            if n>200: raise ValueError('Не более 200 записей за импорт.')
            if None in row or any(v is None for v in row.values()): raise ValueError(f'Строка {n}: неверное число столбцов.')
            data={'title':row['title'],'due':row.get('due',''),'status':''}
            st=row.get('status','').strip()
            if st:
                if st.casefold() not in names: raise ValueError(f'Строка {n}: неизвестный статус.')
                data['status']=names[st.casefold()]
            for code in flds:
                if code in row: data['v_'+code]=row[code]
            try: persist_record(b,s,data,include_files=False)
            except ValueError as exc: raise ValueError(f'Строка {n}: {exc}') from exc
    except (UnicodeError,csv.Error) as exc: raise ValueError('Некорректный CSV в UTF-8.') from exc


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def section_page(request,key):
    b=scoped(request); s=section_or_404(b,key); error=''
    if request.method=='POST':
        try:
            with transaction.atomic():
                b=lock(b);s=section_for(b,key)
                action=request.POST.get('action')
                if action=='import': import_csv(b,s,op_excel.convert(request.FILES.get('csv')))
                elif action=='status':
                    obj=get_object_or_404(s.records,pk=request.POST.get('pk'),archived=False)
                    target=get_object_or_404(s.statuses,pk=request.POST.get('status'),archived=False)
                    if 'previous' in request.POST and str(obj.status_id or '')!=request.POST['previous']:
                        raise ValueError('Этап уже изменён. Обновите страницу.')
                    if obj.status_id!=target.pk:
                        obj.status=target;obj.save(update_fields=['status','updated_at']);audit(s,'record_update',obj,'Статус: '+target.name);task_rules(obj,'status')
                elif action in ('archive','restore'):
                    obj=get_object_or_404(s.records,pk=request.POST.get('pk'))
                    obj.archived=action=='archive';obj.save(update_fields=['archived','updated_at']);audit(s,action,obj)
                else: raise ValueError('Операция недоступна.')
            if action=='status':return redirect(request.get_full_path())
            return redirect('custom_section',key=key)
        except (ValueError,IntegrityError) as exc: error=str(exc)
    fields,matching=filtered_rows(b,s,request.GET)
    if request.GET.get('export')=='csv': return export_csv(s,fields,matching)
    if request.GET.get('export')=='xlsx': return op_excel.export(s,fields,matching)
    shown=[f for f in fields if f.visible and f.kind!='file']
    from .system40 import VIEWS,kind
    if kind(s) in VIEWS and VIEWS[kind(s)][0]=='agenda' and not request.GET.get('sort'):
        focus=VIEWS[kind(s)][2]
        matching.sort(key=lambda x:x[1].get(focus) or str(x[0].due or '9999-12-31'))
    page=Paginator(matching,25).get_page(request.GET.get('page'))
    rows=[{'record':r,'cells':[cells.get(f.code,'') for f in shown]} for r,cells in page]
    totals=[]
    for f in shown:
        if f.kind not in NUMERIC|{'formula'}: continue
        numbers=[Decimal(cells[f.code]) for r,cells in matching if cells.get(f.code)]
        if numbers: totals.append({'name':f.name,'total':sum(numbers,Decimal(0)),'average':(sum(numbers,Decimal(0))/len(numbers)).quantize(Decimal('.01'))})
    board=[]
    if request.GET.get('view')=='board' and request.GET.get('archive')!='1':
        for st in s.statuses.all():
            records=[r for r,c in matching if r.status_id==st.pk]
            if records or not st.archived: board.append({'name':st.name,'records':records[:100],'count':len(records)})
        without=[r for r,c in matching if r.status_id is None]
        if without: board.append({'name':'Без статуса','records':without[:100],'count':len(without)})
    status_counts=[(st.name,sum(r.status_id==st.pk for r,cells in matching)) for st in s.statuses.all()]
    query=request.GET.copy();query.pop('page',None);query.pop('export',None)
    from .system40 import VIEWS,kind,workspace
    if kind(s) in VIEWS and not request.GET.get('view') and request.GET.get('archive')!='1':
        return render(request,'workspace40.html',dict(business=b,section=s,w=workspace(b,s,matching,fields,page),
            statuses=s.statuses.filter(archived=False),page=page,query_string=query.urlencode(),error=error))
    return render(request,'constructor_section.html',dict(business=b,section=s,fields=shown,all_fields=[f for f in fields if f.kind!='file'],rows=rows,page=page,
          statuses=s.statuses.filter(archived=False),count=len(matching),totals=totals,board=board,status_counts=status_counts,query_string=query.urlencode(),error=error,archived=request.GET.get('archive')=='1'))


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def record_page(request,key,pk=None):
    b=scoped(request);s=section_or_404(b,key)
    obj=get_object_or_404(s.records,pk=pk,archived=False) if pk else None
    if not pk and s.template_key=='preset:delivery' and request.GET.get('order','').isdigit():
        order=b.workorders.filter(pk=request.GET['order']).first()
    else:order=None
    transfer=pk and 'transfer' in request.POST
    form=RecordForm(request.POST if request.method=='POST' and not transfer else None,request.FILES if request.method=='POST' else None,business=b,section=s,record=obj)
    if order:form.initial.update(title=order.title,v_order=order.pk,v_client=order.client_id,v_staff=order.staff_id,due=order.deadline)
    error=''
    if request.method=='POST':
        try:
            if transfer:
                bridges.execute(b,key,pk,request.POST['transfer'])
                return redirect('custom_record',key=key,pk=pk)
            obj=persist_record(b,s,request.POST,request.FILES,record_id=pk)
            return redirect('custom_section',key=key)
        except (ValueError,IntegrityError) as exc: error=str(exc)
    fields=list(s.fields.filter(archived=False)); computed=[(f.name,display_value(f,obj,fields)) for f in fields if obj and f.kind=='formula']
    return render(request,'constructor_record.html',dict(business=b,section=s,record=obj,form=form,error=error,transfer=bridges.preview(b,obj),computed=computed,attachments=obj.attachments.select_related('field').defer('content') if obj else [],tasks=obj.tasks.all() if obj else [],history=s.audit.filter(record=obj)[:20] if obj else []))


@login_required(login_url='/')
@require_http_methods(['GET'])
def attachment(request,pk):
    b=scoped(request)
    obj=get_object_or_404(m.CustomAttachment.objects.select_related('record__section'),pk=pk,record__section__business=b)
    section_or_404(b,obj.record.section.nav_key)
    resp=FileResponse(io.BytesIO(bytes(obj.content)),as_attachment=True,filename=obj.filename,content_type='application/octet-stream')
    resp['X-Content-Type-Options']='nosniff'; resp['Cache-Control']='private, no-store'
    return resp


class TaskForm(forms.Form):
    title=forms.CharField(label='Задача',max_length=160)
    due=forms.DateField(label='Срок',widget=forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d'))
    staff=forms.ModelChoiceField(label='Ответственный',queryset=m.Staff.objects.none(),required=False)


@login_required(login_url='/')
@xframe_options_exempt
@require_http_methods(['GET','POST'])
def tasks(request):
    b=scoped(request)
    if not (b.module_preferences or {}).get('custom_tasks',False): return redirect('module_settings')
    form=TaskForm(request.POST if request.POST.get('action')=='add' else None,initial={'due':timezone.localdate()})
    form.fields['staff'].queryset=b.staff.filter(active=True)
    from .adaptive import enabled
    if not enabled(b,'staff'):form.fields.pop('staff')
    error=''
    if request.method=='POST':
        try:
            with transaction.atomic():
                b=lock(b)
                action=request.POST.get('action')
                if action=='add':
                    if not form.is_valid(): raise ValueError(errors(form))
                    m.CustomTask.objects.create(business=b,**form.cleaned_data)
                elif action in ('done','open'):
                    task=get_object_or_404(b.custom_tasks,pk=request.POST.get('pk'))
                    task.done=action=='done';task.completed_at=timezone.now() if task.done else None;task.save(update_fields=['done','completed_at'])
                else: raise ValueError('Операция недоступна.')
            return redirect('custom_tasks')
        except (ValueError,IntegrityError) as exc: error=str(exc)
    qs=b.custom_tasks.select_related('record__section','staff')
    status=request.GET.get('status','open')
    if status=='open': qs=qs.filter(done=False)
    elif status=='done': qs=qs.filter(done=True)
    elif status=='overdue': qs=qs.filter(done=False,due__lt=timezone.localdate())
    return render(request,'constructor_tasks.html',dict(business=b,form=form,tasks=qs[:300],error=error,status=status,today=timezone.localdate()))
