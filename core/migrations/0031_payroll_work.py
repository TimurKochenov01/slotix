from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [('core', '0030_rental_retail')]
    operations = [
        migrations.AddField(model_name='workorder', name='staff', field=models.ForeignKey(to='core.staff', on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, verbose_name='Ответственный сотрудник')),
        migrations.AddField(model_name='payrollaccrual', name='rate', field=models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)),
    ]
