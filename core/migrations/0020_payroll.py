from django.db import migrations, models
from django.db.models import deletion
from django.core.validators import MinValueValidator
from django.utils import timezone
class Migration(migrations.Migration):
    dependencies=[('core','0019_passes_rental')]
    operations=[
        migrations.CreateModel(name='PayrollAccrual',fields=[('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),('business',models.ForeignKey('core.business',on_delete=deletion.CASCADE)),('staff',models.ForeignKey('core.staff',on_delete=deletion.PROTECT)),('month',models.DateField()),('kind',models.CharField(max_length=12,choices=[('fixed','Оклад'),('percent','Процент'),('piecework','Сдельная')])),('amount',models.DecimalField(max_digits=12,decimal_places=2,validators=[MinValueValidator(0.01)])),('paid',models.DecimalField(max_digits=12,decimal_places=2,default=0))],options={'unique_together':{('business','staff','month','kind')}}),
        migrations.CreateModel(name='PayrollPayment',fields=[('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),('accrual',models.ForeignKey('core.payrollaccrual',on_delete=deletion.CASCADE,related_name='payments')),('expense',models.OneToOneField('core.expense',on_delete=deletion.CASCADE)),('amount',models.DecimalField(max_digits=12,decimal_places=2)),('day',models.DateField(default=timezone.localdate))]),
    ]
