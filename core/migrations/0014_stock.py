from django.db import migrations, models
import django.db.models.deletion
import django.core.validators

class Migration(migrations.Migration):
    dependencies = [('core', '0013_module_preferences')]
    operations = [
        migrations.CreateModel(name='StockProduct', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')), ('name', models.CharField(max_length=120)), ('quantity', models.PositiveIntegerField(default=0)), ('cost', models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[django.core.validators.MinValueValidator(0)])), ('minimum', models.PositiveIntegerField(default=0)), ('business', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='stock_products', to='core.business'))]),
        migrations.CreateModel(name='StockMovement', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')), ('delta', models.IntegerField()), ('created_at', models.DateTimeField(auto_now_add=True)), ('product', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='movements', to='core.stockproduct'))]),
    ]
