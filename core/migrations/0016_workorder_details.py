from django.db import migrations, models
import django.db.models.deletion
class Migration(migrations.Migration):
    dependencies = [('core','0015_workorder')]
    operations = [migrations.AlterField(model_name='workorder',name='client',field=models.ForeignKey(to='core.client',on_delete=django.db.models.deletion.PROTECT,related_name='workorders',null=True,blank=True)), migrations.AddField(model_name='workorder',name='client_name',field=models.CharField(max_length=120,blank=True,default='',verbose_name='Имя клиента'),preserve_default=False), migrations.AddField(model_name='workorder',name='completed_on',field=models.DateField(null=True,blank=True))]
