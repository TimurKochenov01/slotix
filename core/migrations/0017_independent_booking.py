from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [('core','0016_workorder_details')]
    operations = [
        migrations.AlterField(model_name='booking', name='client', field=models.ForeignKey(blank=True,null=True,on_delete=django.db.models.deletion.PROTECT,related_name='bookings',to='core.client',verbose_name='Клиент')),
        migrations.AlterField(model_name='booking', name='service', field=models.ForeignKey(blank=True,null=True,on_delete=django.db.models.deletion.PROTECT,to='core.service',verbose_name='Услуга')),
        migrations.AlterField(model_name='booking', name='staff', field=models.ForeignKey(blank=True,null=True,on_delete=django.db.models.deletion.PROTECT,to='core.staff',verbose_name='Сотрудник')),
        migrations.AddField(model_name='booking',name='client_name',field=models.CharField(blank=True,max_length=120)),
        migrations.AddField(model_name='booking',name='client_phone',field=models.CharField(blank=True,max_length=40)),
        migrations.AddField(model_name='booking',name='service_name',field=models.CharField(blank=True,max_length=120)),
    ]
