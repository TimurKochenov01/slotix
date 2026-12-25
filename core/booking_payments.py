from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.db.models import Sum, F
from django.utils import timezone
from .models import Booking, BookingPayment, Business
from uuid import uuid4

def paid(booking):
    return booking.payments.aggregate(total=Sum('amount'))['total'] or Decimal(0)

@transaction.atomic
def accept(business, booking_id, amount, method, token=None):
    Business.objects.filter(pk=business.pk).update(name=F('name'))
    business.refresh_from_db()
    if not business.access_active: raise ValueError('Подписка неактивна.')
    booking=Booking.objects.select_for_update().filter(business=business,pk=booking_id).first()
    from .modules import feature_enabled
    if not booking or booking.status!='done' and not (booking.status=='planned' and feature_enabled(business,'bookings','deposit')):
        raise ValueError('Для аванса включите предоплату в настройках записей.')
    if method not in ('cash','card','transfer'): raise ValueError('Укажите способ оплаты.')
    try:
        amount=Decimal(str(amount))
        if not amount.is_finite() or amount<=0 or amount!=amount.quantize(Decimal('.01')): raise ValueError('Некорректная сумма.')
    except (InvalidOperation,TypeError): raise ValueError('Некорректная сумма.')
    token=token or uuid4().hex
    previous=BookingPayment.objects.filter(token=token).first()
    if previous:
        if previous.booking_id!=booking.pk or previous.amount!=amount or previous.method!=method: raise ValueError('Повторный ключ оплаты.')
        return booking
    if amount>booking.price-paid(booking): raise ValueError('Сумма превышает остаток задолженности.')
    BookingPayment.objects.create(booking=booking,amount=amount,method=method,token=token,day=timezone.localdate())
    return booking
