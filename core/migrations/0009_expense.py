from django.db import migrations, models
import django.db.models.deletion
import django.core.validators

class Migration(migrations.Migration):
    dependencies = [('core', '0008_business_paid_until')]
    operations = [migrations.CreateModel(name='Expense', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('day', models.DateField('Дата')),
        ('title', models.CharField('Назначение', max_length=150)),
        ('amount', models.DecimalField('Сумма, ₽', max_digits=12, decimal_places=2, validators=[django.core.validators.MinValueValidator(0.01)])),
        ('planned', models.BooleanField('Запланированный расход', default=False)),
        ('business', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='expenses', to='core.business')),
    ])]
