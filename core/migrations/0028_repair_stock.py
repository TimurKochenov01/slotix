from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('core', '0027_service_materials')]
    operations = [migrations.AddField(model_name='stockmovement', name='repair_part', field=models.ForeignKey(to='core.repairpart', on_delete=models.SET_NULL, null=True, blank=True, related_name='stock_movements'))]
