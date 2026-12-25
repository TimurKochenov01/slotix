from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0007_notifications")]
    operations = [
        migrations.AddField(
            model_name="business", name="paid_until",
            field=models.DateTimeField(null=True, blank=True, verbose_name="Подписка до"),
        ),
    ]
