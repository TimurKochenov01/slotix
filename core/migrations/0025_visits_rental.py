from django.db import migrations, models
from django.core.validators import MinValueValidator
from django.utils import timezone
class Migration(migrations.Migration):
    dependencies=[("core","0024_loyalty")]
    operations=[
migrations.CreateModel(name='FieldVisit', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('business', models.ForeignKey(to="core.business", on_delete=models.CASCADE)),
('client', models.ForeignKey(to="core.client", on_delete=models.PROTECT, null=True, blank=True)),
('staff', models.ForeignKey(to="core.staff", on_delete=models.PROTECT, null=True, blank=True)),
('name', models.CharField(max_length=120)),
('address', models.CharField(max_length=300)),
('start', models.DateTimeField()),
('end', models.DateTimeField()),
('price', models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])),
('travel', models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])),
('cost', models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])),
('note', models.TextField(blank=True)),
('status', models.CharField(max_length=12, default='planned', choices=[('planned', 'Запланирован'), ('done', 'Выполнен'), ('cancelled', 'Отменён')])),
('completed_at', models.DateTimeField(null=True, blank=True))]),
migrations.CreateModel(name='RentalTariff', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('room', models.ForeignKey(to="core.room", on_delete=models.CASCADE)),
('weekday', models.PositiveSmallIntegerField(choices=[(0, 'Понедельник'), (1, 'Вторник'), (2, 'Среда'), (3, 'Четверг'), (4, 'Пятница'), (5, 'Суббота'), (6, 'Воскресенье')])),
('rate', models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)]))], options={'unique_together': {('room','weekday')}}),
migrations.CreateModel(name='VisitRentalPayment', fields=[('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
('visit', models.ForeignKey(to="core.fieldvisit", on_delete=models.PROTECT, null=True, blank=True, related_name='payments')),
('rental', models.ForeignKey(to="core.rentalsession", on_delete=models.PROTECT, null=True, blank=True, related_name='payments')),
('amount', models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])),
('day', models.DateField(default=timezone.localdate)),
('token', models.UUIDField(unique=True))]),
migrations.AddField(model_name="rentalsession",name="planned_end",field=models.DateTimeField(null=True,blank=True)),
migrations.AddField(model_name="rentalsession",name="tariff_snapshot",field=models.JSONField(default=dict,blank=True))
]
