from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [('core', '0029_retail_loyalty')]
    operations = [migrations.AddField(model_name='retailreceipt', name='rental', field=models.ForeignKey(to='core.rentalsession', null=True, blank=True, on_delete=django.db.models.deletion.PROTECT, related_name='retail_receipts'))]
