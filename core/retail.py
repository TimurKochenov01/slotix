from decimal import Decimal
from uuid import UUID, uuid4
from django import forms
from django.db import transaction, IntegrityError
from django.db.models import F
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from .models import Business, StockProduct, StockMovement, RetailReceipt, RetailSale, RetailPayment, Client, LoyaltyAccount, GiftCertificate, LoyaltyOperation
from .modules import core_enabled, feature_enabled
from .extended import enabled, return_sale
from .workspaces import active_business

money = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0)
methods = ('cash','card','transfer')

def token(value):
    return str(UUID(value or ''))

@transaction.atomic
def create_receipt(b, rows, client, paid, method, key, bonus=Decimal(0), gift_id=None, gift_amount=Decimal(0), full=False, rental=None, discount=Decimal(0)):
    Business.objects.filter(pk=b.pk).update(name=F("name"))
    Business.objects.select_for_update().get(pk=b.pk)
    if RetailReceipt.objects.filter(business=b,token=key).exists(): return
    if client and client.business_id != b.pk: raise ValueError('Неверный клиент')
    if rental and (rental.business_id != b.pk or rental.ended or rental.client_id != (client.pk if client else None)): raise ValueError("Аренда недоступна")
    receipt=RetailReceipt.objects.create(business=b,client=client,token=key,rental=rental,bonus_rate=b.loyalty_bonus_rate)
    total=Decimal(0)
    for pid, qty, price in rows:
        p=StockProduct.objects.select_for_update().get(business=b,pk=pid)
        if qty < 1 or price < 0: raise ValueError('Неверное количество или цена')
        if not StockProduct.objects.filter(pk=p.pk,quantity__gte=qty).update(quantity=F('quantity')-qty): raise ValueError('Недостаточно товара: '+p.name)
        RetailSale.objects.create(business=b,receipt=receipt,client=client,product=p,quantity=qty,price=price,unit_cost=p.cost)
        StockMovement.objects.create(product=p,delta=-qty)
        total+=qty*price
    if discount:
        if discount<0 or discount>100 or not feature_enabled(b,'sales','discount'):raise ValueError('Недоступная скидка.')
        receipt.discount_amount=(total*discount/100).quantize(Decimal('.01'))
        total-=receipt.discount_amount
        receipt.save(update_fields=['discount_amount'])
    if client and enabled(b,'loyalty') and core_enabled(b,'clients'):
        a,_=LoyaltyAccount.objects.get_or_create(client=client)
        a=LoyaltyAccount.objects.select_for_update().get(pk=a.pk)
        loyalty_discount=(total*a.discount/100).quantize(Decimal('.01'))
        receipt.discount_amount+=loyalty_discount
        total-=loyalty_discount
        if bonus<0 or bonus>a.balance or bonus>total: raise ValueError('Недостаточно бонусов или превышена сумма чека')
        if bonus:
            a.balance-=bonus; receipt.bonus_used=bonus; total-=bonus
            log(receipt,'sale_bonus',bonus)
        if gift_amount:
            gift=GiftCertificate.objects.select_for_update().filter(pk=gift_id,business=b,client=client,expires__gte=timezone.localdate()).first()
            if not gift or gift_amount<0 or gift_amount>gift.balance or gift_amount>total: raise ValueError('Недействительный сертификат или сумма')
            gift.balance-=gift_amount; gift.save(update_fields=['balance'])
            receipt.gift=gift; receipt.gift_used=gift_amount; total-=gift_amount
            log(receipt,'sale_gift',gift_amount,gift)
        a.save(update_fields=['balance']); receipt.save()
    elif bonus or gift_amount: raise ValueError('Подключите лояльность и выберите клиента')
    if full: paid=total
    if not rows or paid>total or paid<0 or (paid and method not in methods): raise ValueError('Проверьте сумму оплаты')
    if paid: RetailPayment.objects.create(receipt=receipt,amount=paid,method=method,token=key)
    earn(receipt,b)

def log(r,kind,amount,gift=None):
    LoyaltyOperation.objects.create(business=r.business,client=r.client,kind=kind,amount=amount,certificate=gift,note=f'Чек №{r.pk}',token=uuid4())

def earn(r,b):
    if not r.client_id or not enabled(b,'loyalty') or not core_enabled(b,'clients') or r.debt or r.returned_on: return
    amount=(Decimal(r.paid)*r.bonus_rate/100).quantize(Decimal('.01'))-r.bonus_earned
    if amount>0:
        a,_=LoyaltyAccount.objects.get_or_create(client=r.client)
        LoyaltyAccount.objects.filter(pk=a.pk).update(balance=F('balance')+amount)
        r.bonus_earned+=amount; r.save(update_fields=['bonus_earned']); log(r,'sale_earn',amount)


@transaction.atomic
def change_receipt(b, pk, action, amount, method, key, rental=None):
    Business.objects.filter(pk=b.pk).update(name=F("name"))
    Business.objects.select_for_update().get(pk=b.pk)
    r=get_object_or_404(RetailReceipt.objects.select_for_update(),business=b,pk=pk)
    if r.rental_id != (rental.pk if rental else None): raise ValueError('Управляйте чеком в разделе аренды')
    if RetailPayment.objects.filter(receipt=r,token=key).exists(): return
    if r.returned_on: raise ValueError('Чек возвращён')
    if action=='pay':
        if amount<=0 or amount>r.debt or method not in methods: raise ValueError('Проверьте сумму оплаты')
        RetailPayment.objects.create(receipt=r,amount=amount,method=method,token=key)
        earn(r,b)
    elif action=='return':
        if r.client_id and (r.bonus_used or r.bonus_earned or r.gift_used):
            a=LoyaltyAccount.objects.select_for_update().get(client=r.client)
            if a.balance+r.bonus_used<r.bonus_earned: raise ValueError('Начисленные бонусы уже потрачены; сначала восстановите баланс')
            a.balance+=r.bonus_used-r.bonus_earned; a.save(update_fields=['balance'])
            if r.bonus_used: log(r,'sale_bonus_return',r.bonus_used)
            if r.bonus_earned: log(r,'sale_earn_return',r.bonus_earned)
            if r.gift_used:
                GiftCertificate.objects.filter(pk=r.gift_id,business=b).update(balance=F('balance')+r.gift_used)
                log(r,'sale_gift_return',r.gift_used,r.gift)

        from .models import Operation
        branch_sale=Operation.objects.filter(business=b,receipt=r,action="sell").first()
        for line in r.lines.all():
            if branch_sale:
                from .operations import adjust
                adjust(b,line.product,branch_sale.outlet,line.quantity)
                continue
            StockProduct.objects.filter(pk=line.product_id,business=b).update(quantity=F('quantity')+line.quantity)
            StockMovement.objects.create(product=line.product,delta=line.quantity)
        r.lines.update(returned=True,returned_on=timezone.localdate())
        for p in list(r.payments.all()):
            RetailPayment.objects.create(receipt=r,amount=-p.amount,method=p.method,token=str(uuid4()))
        r.returned_on=timezone.localdate(); r.save(update_fields=['returned_on'])


def retail(request):
    b=active_business(request)
    if not b or not b.setup_completed or not enabled(b,'sales'): return redirect('module_settings')
    inventory=enabled(b,'inventory'); error=''
    returns=feature_enabled(b,'sales','returns')
    if request.method=='POST' and b.access_active and inventory:
        try:
            action=request.POST.get('action'); key=token(request.POST.get('token'))
            if action=='add':
                ids=request.POST.getlist('product'); quantities=request.POST.getlist('quantity'); prices=request.POST.getlist('price')
                if not 1<=len(ids)<=50 or len(ids)!=len(quantities) or len(ids)!=len(prices): raise ValueError('Проверьте позиции')
                rows=[]
                for pid,q,price in zip(ids,quantities,prices):
                    if not pid: continue
                    qty=forms.IntegerField(min_value=1,max_value=1000000).clean(q)
                    product=get_object_or_404(StockProduct,business=b,pk=pid)
                    rows.append((product.pk,qty,money.clean(price) if price else product.retail_price))
                client=None
                if core_enabled(b,'clients') and request.POST.get('client'): client=get_object_or_404(Client,business=b,pk=request.POST['client'])
                create_receipt(b,rows,client,money.clean(request.POST.get('paid') or '0'),request.POST.get('method'),key,money.clean(request.POST.get('bonus') or '0'),request.POST.get('gift') or None,money.clean(request.POST.get('gift_amount') or '0'),request.POST.get('full')=='1',discount=money.clean(request.POST.get('discount') or '0'))
            elif action=='pay' or (action=='return' and returns):
                change_receipt(b,request.POST.get('pk'),action,money.clean(request.POST.get('paid') or '0'),request.POST.get('method'),key)
            elif action=='legacy_return' and returns:
                sale=get_object_or_404(RetailSale,business=b,receipt__isnull=True,pk=request.POST.get('pk'))
                return_sale(b,sale.pk)
            return redirect('extended_module',key='sales')
        except (ValueError, forms.ValidationError, StockProduct.DoesNotExist, IntegrityError) as e:
            error='Операция не проведена. '+str(e) if not isinstance(e,IntegrityError) else 'Операция уже проведена или конфликт данных.'
    receipts=list(RetailReceipt.objects.filter(business=b).prefetch_related('lines__product','payments').order_by('-pk'))
    for r in receipts: r.form_token=str(uuid4())
    return render(request,'retail.html',dict(client_enabled=core_enabled(b,'clients'),discounts=feature_enabled(b,"sales","discount"),loyalty=enabled(b,'loyalty') and core_enabled(b,'clients'),gifts=GiftCertificate.objects.filter(business=b,expires__gte=timezone.localdate(),balance__gt=0).select_related('client'),business=b,inventory=inventory,returns=returns,error=error,products=b.stock_products.filter(quantity__gt=0).order_by('name'),clients=b.clients.all() if core_enabled(b,'clients') else [],receipts=receipts,legacy=RetailSale.objects.filter(business=b,receipt__isnull=True).select_related('product','client').order_by('-pk'),token=str(uuid4())))
