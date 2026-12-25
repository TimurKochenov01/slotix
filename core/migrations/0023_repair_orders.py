from django.db import migrations, models
from django.core.validators import MinValueValidator
from django.utils import timezone

class Migration(migrations.Migration):
    dependencies = [("core", "0022_groups_extended")]
    operations = [
migrations.CreateModel(name='RepairOrder', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('business', models.ForeignKey(to="core.business", on_delete=models.CASCADE)),
('vehicle', models.ForeignKey(to="core.vehicle", on_delete=models.PROTECT)),
('staff', models.ForeignKey(to="core.staff", on_delete=models.PROTECT, null=True, blank=True)),
('post', models.ForeignKey(to="core.room", on_delete=models.PROTECT, null=True, blank=True)),
('title', models.CharField('Работы', max_length=160)),
('labor', models.DecimalField('Стоимость работ', max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])),
('day', models.DateField(default=timezone.localdate)),
('deadline', models.DateField(null=True, blank=True)),
('notes', models.TextField(blank=True, max_length=2000)),
('status', models.CharField(max_length=12, choices=[('new', 'Новый'), ('work', 'В работе'), ('done', 'Выполнен'), ('cancelled', 'Отменён')], default='new')),
('completed_on', models.DateField(null=True, blank=True))]),
migrations.CreateModel(name='RepairPart', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('order', models.ForeignKey(to="core.repairorder", on_delete=models.CASCADE, related_name='parts')),
('product', models.ForeignKey(to="core.stockproduct", on_delete=models.PROTECT)),
('quantity', models.PositiveIntegerField(validators=[MinValueValidator(1)])),
('price', models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])),
('unit_cost', models.DecimalField(max_digits=10, decimal_places=2, default=0))]),
migrations.CreateModel(name='RepairPayment', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('order', models.ForeignKey(to="core.repairorder", on_delete=models.CASCADE, related_name='payments')),
('amount', models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])),
('day', models.DateField(default=timezone.localdate)),
('token', models.UUIDField(unique=True))])
]
