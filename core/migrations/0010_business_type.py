from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('core', '0009_expense')]
    operations = [migrations.AddField(model_name='business', name='business_type', field=models.CharField(max_length=24, blank=True, default='', choices=[('beauty','Красота и уход'),('auto','Автоуслуги'),('rental','Почасовая аренда'),('education','Спорт и обучение'),('solo','Частные специалисты')]))]
