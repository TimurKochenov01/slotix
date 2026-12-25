from django.db import migrations, models
from django.core.validators import MinValueValidator

class Migration(migrations.Migration):
    dependencies = [('core', '0026_retail_receipts')]
    operations = [
        migrations.CreateModel(name='ServiceMaterial', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')), ('service', models.ForeignKey(to='core.service', on_delete=models.CASCADE, related_name='materials')), ('product', models.ForeignKey(to='core.stockproduct', on_delete=models.PROTECT)), ('quantity', models.PositiveIntegerField(validators=[MinValueValidator(1)]))], options={'unique_together': {('service','product')}}),
        migrations.CreateModel(name='BookingMaterial', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')), ('booking', models.ForeignKey(to='core.booking', on_delete=models.CASCADE, related_name='material_usage')), ('product', models.ForeignKey(to='core.stockproduct', on_delete=models.PROTECT)), ('quantity', models.PositiveIntegerField()), ('unit_cost', models.DecimalField(max_digits=10, decimal_places=2))], options={'unique_together': {('booking','product')}}),
    ]
