"""Remove the records owned by a single workspace, respecting FK ownership."""
from django.apps import apps
from django.db import models,connection
from django.db.models import Q
from django.db.models.deletion import ProtectedError

# Records whose workspace is inherited from a parent instead of a business field.
PATHS={
    'StaffSchedule':'staff__business','StockMovement':'product__business',
    'ProjectTask':'project__business','PassAttendance':'subscription__business',
    'PayrollPayment':'accrual__business','GroupParticipant':'session__business',
    'RepairPart':'order__business','RepairPayment':'order__business',
    'LoyaltyAccount':'client__business','RentalTariff':'room__business',
    'RetailPayment':'receipt__business','ServiceMaterial':'service__business',
    'BookingMaterial':'booking__business','BookingPayment':'booking__business',
    'PassPayment':'subscription__business','RentalTimeTariff':'room__business',
    'VisitMaterial':'visit__business','CustomStatus':'section__business',
    'CustomField':'section__business','CustomRecord':'section__business',
    'CustomAttachment':'record__section__business','CustomRule':'section__business',
    'CustomAudit':'section__business','StockDocumentLine':'document__business',
    'StockDocumentPayment':'document__business','BinBalance':'outlet__business',
    'Cycle':'record__section__business','Workflow':'section__business',
    'WorkOrderPayment':'order__business',
}

def purge(business):
    """Called after name confirmation, inside the caller's transaction."""
    # Migration 0033 creates this historical table using RunPython;
    # it is not a normal runtime ORM model.
    domain=[m for m in apps.get_app_config('core').get_models() if m._meta.db_table!='core_group_payment']
    scope={}
    for model in domain:
        name=model.__name__
        if name=='Business':scope[model]=Q(pk=business.pk)
        elif name=='VisitRentalPayment':scope[model]=Q(visit__business=business)|Q(rental__business=business)
        elif 'business' in {f.name for f in model._meta.fields}:scope[model]=Q(business=business)
        elif name in PATHS:scope[model]=Q(**{PATHS[name]:business})
        else:raise ProtectedError('Не определена принадлежность записей: '+name,[])
    # A payment linked to both a visit and a rental in different businesses
    # is corrupt. Do not allow even the explicitly confirmed purge to erase it.
    from .models import VisitRentalPayment
    if VisitRentalPayment.objects.filter(
        Q(visit__business=business, rental__isnull=False)&~Q(rental__business=business)
        |Q(rental__business=business, visit__isnull=False)&~Q(visit__business=business)
    ).exists():
        raise ProtectedError('Обнаружена связь с другой CRM',[])
    # Verify foreign workspace references before touching any records. A corrupt
    # reference must never turn deletion of one workspace into deletion outside it.
    edges={model:set() for model in domain}
    for model in domain:
        for f in model._meta.fields:
            if not isinstance(f,models.ForeignKey) or f.related_model not in scope:continue
            target=f.related_model
            if model==target:raise ProtectedError('Неизвестная циклическая связь',[])
            if model.objects.filter(**{f.attname+'__in':target.objects.filter(scope[target]).values('pk')}).exclude(scope[model]).exists():
                raise ProtectedError('Обнаружена связь с другой CRM',[])
            if f.remote_field.on_delete in (models.CASCADE,models.PROTECT,models.RESTRICT):
                edges[target].add(model)
    with connection.cursor() as cursor:
        cursor.execute('DELETE FROM core_group_payment WHERE participant_id IN (SELECT p.id FROM core_groupparticipant p JOIN core_groupsession s ON s.id=p.session_id WHERE s.business_id=%s)',[business.pk])
    remaining=set(domain)
    while remaining:
        ready=sorted((model for model in remaining if not edges[model]&remaining),key=lambda m:m.__name__)
        if not ready:raise ProtectedError('Обнаружена циклическая связь',[])
        for model in ready:
            model.objects.filter(scope[model]).delete()
            remaining.remove(model)
