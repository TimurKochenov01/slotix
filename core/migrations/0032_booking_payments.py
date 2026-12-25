from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone
import django.core.validators
class Migration(migrations.Migration):
    dependencies = [('core','0031_payroll_work')]
    operations = [migrations.CreateModel(name='BookingPayment', fields=[('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),('amount',models.DecimalField(max_digits=10,decimal_places=2,validators=[django.core.validators.MinValueValidator(0.01)])),('day',models.DateField(default=django.utils.timezone.localdate)),('method',models.CharField(max_length=12,choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод')])),('token',models.CharField(max_length=64,unique=True)),('created_at',models.DateTimeField(auto_now_add=True)),('booking',models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,related_name='payments',to='core.booking'))])]
