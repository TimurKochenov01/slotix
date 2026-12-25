from django.core.exceptions import ValidationError
from django.db.models import F
from .models import BookingMaterial, StockProduct, StockMovement, ServiceMaterial
from .modules import feature_enabled, module_rows

def enabled(business):
    return (feature_enabled(business, 'services', 'materials') or feature_enabled(business,'inventory','consumption')) and any(r['key']=='inventory' and r['selected'] for r in module_rows(business))

def restore(booking):
    for row in booking.material_usage.select_related('product').order_by('product_id'):
        if not StockProduct.objects.filter(pk=row.product_id, business=booking.business, quantity__lte=2147483647-row.quantity).update(quantity=F('quantity')+row.quantity):
            raise ValidationError('Невозможно восстановить остаток материала.')
        StockMovement.objects.create(product_id=row.product_id, delta=row.quantity)
    booking.material_usage.all().delete()

def sync(booking, old_status, old_service):
    # Caller holds the business write lock and an atomic transaction.
    if old_status == 'done' and booking.status == 'done' and old_service == booking.service_id:
        return
    restore(booking)
    if booking.status != 'done' or not booking.service_id or not enabled(booking.business):
        return
    for row in ServiceMaterial.objects.filter(service_id=booking.service_id, service__business=booking.business).order_by('product_id'):
        product = StockProduct.objects.select_for_update().filter(pk=row.product_id, business=booking.business).first()
        if not product or not StockProduct.objects.filter(pk=row.product_id, business=booking.business, quantity__gte=row.quantity).update(quantity=F('quantity')-row.quantity):
            raise ValidationError('Недостаточно расходных материалов: ' + (product.name if product else 'товар недоступен'))
        BookingMaterial.objects.create(booking=booking, product=product, quantity=row.quantity, unit_cost=product.cost)
        StockMovement.objects.create(product=product, delta=-row.quantity)
