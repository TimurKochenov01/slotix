from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [('core', '0006_business_online_booking')]
    operations = [
        migrations.AddField('business', 'notify_new', models.BooleanField('Новые онлайн-записи', default=True)),
        migrations.AddField('business', 'notify_changes', models.BooleanField('Перенос и отмена записи', default=True)),
        migrations.AddField('business', 'notify_hour', models.BooleanField('Напоминание за 1 час', default=True)),
        migrations.AddField('business', 'notify_day', models.BooleanField('Напоминание за 24 часа', default=False)),
        migrations.CreateModel(
            name='Notification',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(max_length=160, unique=True)),
                ('kind', models.CharField(max_length=20)),
                ('message', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('sent_at', models.DateTimeField(blank=True, null=True)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('next_attempt', models.DateTimeField(default=django.utils.timezone.now)),
                ('business', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='core.business')),
                ('booking', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='core.booking')),
            ],
        ),
    ]
