from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('core', '0012_multiple_businesses')]
    operations = [migrations.AddField(model_name='business', name='module_preferences', field=models.JSONField(default=dict, blank=True))]
