from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('core', '0010_business_type')]
    operations = [migrations.AddField(model_name='business', name='setup_completed', field=models.BooleanField(default=False))]
