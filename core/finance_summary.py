from decimal import Decimal
from .models import Expense, PayrollPayment, PayrollAccrual

ZERO = Decimal('0')

def expense_summary(business, start, end):
    expenses = Expense.objects.filter(business=business, day__range=(start,end), planned=False)
    payroll_ids = PayrollPayment.objects.filter(accrual__business=business).values('expense_id')
    payroll = sum((e.amount for e in expenses.filter(pk__in=payroll_ids)), ZERO)
    other = sum((e.amount for e in expenses.exclude(pk__in=payroll_ids)), ZERO)
    return payroll, other

def payroll_balance(business, end):
    rows = PayrollAccrual.objects.filter(business=business, month__lte=end).prefetch_related('payments')
    return sum((max(ZERO, a.amount-sum((p.amount for p in a.payments.all() if p.day<=end), ZERO)) for a in rows), ZERO)
