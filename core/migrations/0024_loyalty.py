from django.db import migrations, models
from django.utils import timezone
class Migration(migrations.Migration):
    dependencies=[("core","0023_repair_orders")]
    operations=[
migrations.CreateModel(name='LoyaltyAccount', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('client', models.OneToOneField(to="core.client", on_delete=models.PROTECT, related_name='loyalty_account')),
('discount', models.DecimalField(max_digits=5, decimal_places=2, default=0)),
('balance', models.DecimalField(max_digits=12, decimal_places=2, default=0))]),
migrations.CreateModel(name='GiftCertificate', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('business', models.ForeignKey(to="core.business", on_delete=models.CASCADE)),
('client', models.ForeignKey(to="core.client", on_delete=models.PROTECT)),
('code', models.CharField(max_length=32, unique=True)),
('nominal', models.DecimalField(max_digits=12, decimal_places=2)),
('balance', models.DecimalField(max_digits=12, decimal_places=2)),
('expires', models.DateField()),
('day', models.DateField(default=timezone.localdate))]),
migrations.CreateModel(name='LoyaltyOperation', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('business', models.ForeignKey(to="core.business", on_delete=models.CASCADE)),
('client', models.ForeignKey(to="core.client", on_delete=models.PROTECT)),
('certificate', models.ForeignKey(to="core.giftcertificate", on_delete=models.PROTECT, null=True, blank=True)),
('kind', models.CharField(max_length=20)),
('amount', models.DecimalField(max_digits=12, decimal_places=2)),
('note', models.CharField(max_length=200)),
('day', models.DateField(default=timezone.localdate)),
('token', models.UUIDField(unique=True))])
]
