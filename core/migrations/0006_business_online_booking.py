from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0005_staffschedule')]
    operations = [
        migrations.AddField(
            model_name='business',
            name='online_booking',
            field=models.BooleanField(default=False, verbose_name='Разрешить онлайн-запись'),
        ),
    ]
