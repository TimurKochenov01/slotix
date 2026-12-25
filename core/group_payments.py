from decimal import Decimal
from django.db import connection
from django.utils import timezone
from django.db import transaction

def history(p):
    with connection.cursor() as c:
        c.execute('SELECT amount, day, method FROM core_group_payment WHERE participant_id=%s ORDER BY id',[p.pk]); rows=[dict(amount=str(Decimal(str(a))),day=str(d),method=m) for a,d,m in c.fetchall()]
    if not rows and p.paid_at: rows=[dict(amount=str(p.price),day=str(timezone.localtime(p.paid_at).date()),method='unknown')]
    return rows

def paid(p): return sum((Decimal(r['amount']) for r in history(p)),Decimal(0))

@transaction.atomic
def pay(p,amount=None,method='unknown',token=None,expected=None):
    p=type(p).objects.select_for_update().get(pk=p.pk)
    old=paid(p)
    if expected is not None and old!=Decimal(str(expected)): raise ValueError('Баланс изменился. Повторите запрос.')
    if p.subscription_id or p.status=='cancelled' or p.session.status=='cancelled': raise ValueError('Оплата недоступна.')
    amount=Decimal(str(amount)) if amount is not None else p.price-old
    if not amount.is_finite() or amount<=0 or amount!=amount.quantize(Decimal('.01')) or old+amount>p.price: raise ValueError('Некорректная сумма или переплата.')
    if method not in ('cash','card','transfer','unknown'): raise ValueError('Неизвестный способ оплаты.')
    from uuid import uuid4
    with connection.cursor() as c:
        c.execute('SELECT id FROM core_group_payment WHERE token=%s',[token or '']);
        if c.fetchone(): raise ValueError('Платёж уже проведён.')
        c.execute('INSERT INTO core_group_payment (participant_id,amount,day,method,token) VALUES (%s,%s,%s,%s,%s)',[p.pk,str(amount),timezone.localdate(),method,token or uuid4().hex])
    if old+amount==p.price: p.paid_at=timezone.now(); p.save(update_fields=['paid_at'])
    return old+amount


@transaction.atomic
def refund(p, amount, method='unknown', token=None):
    """Record a real refund separately; never erase a receipt."""
    from uuid import uuid4
    p=type(p).objects.select_for_update().get(pk=p.pk)
    old=paid(p)
    amount=Decimal(str(amount))
    if not amount.is_finite() or amount<=0 or amount!=amount.quantize(Decimal('.01')) or amount>old:
        raise ValueError('Возврат превышает оплаченный остаток или сумма некорректна.')
    if method not in ('cash','card','transfer','unknown'):
        raise ValueError('Неизвестный способ оплаты.')
    with connection.cursor() as c:
        c.execute('SELECT id FROM core_group_payment WHERE token=%s',[token or ''])
        if c.fetchone(): raise ValueError('Операция уже проведена.')
        c.execute('SELECT id FROM core_group_payment WHERE participant_id=%s',[p.pk])
        if not c.fetchone() and p.paid_at:
            c.execute('INSERT INTO core_group_payment (participant_id,amount,day,method,token) VALUES (%s,%s,%s,%s,%s)',
                      [p.pk,str(p.price),timezone.localtime(p.paid_at).date(),'unknown',uuid4().hex])
        c.execute('INSERT INTO core_group_payment (participant_id,amount,day,method,token) VALUES (%s,%s,%s,%s,%s)',
                  [p.pk,str(-amount),timezone.localdate(),method,token or uuid4().hex])
    p.paid_at=None
    p.save(update_fields=['paid_at'])
    return old-amount
