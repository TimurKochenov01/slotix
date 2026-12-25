from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [('core', '0028_repair_stock')]
    operations = [migrations.AddField(model_name='retailreceipt', name=name, field=models.DecimalField(max_digits=digits, decimal_places=2, default=0)) for name,digits in [('discount_amount',14),('bonus_used',12),('gift_used',12),('bonus_earned',12)]] + [migrations.AddField(model_name='retailreceipt', name='gift', field=models.ForeignKey(to='core.giftcertificate', null=True, blank=True, on_delete=django.db.models.deletion.PROTECT))]
