from django.db import migrations, models
from django.core.validators import MinValueValidator
from django.utils import timezone

class Migration(migrations.Migration):
    dependencies = [('core','0025_visits_rental')]
    operations = [
        migrations.AddField('stockproduct','retail_price',models.DecimalField(max_digits=10,decimal_places=2,default=0,validators=[MinValueValidator(0)])),
        migrations.CreateModel(name='RetailReceipt',fields=[('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),('business',models.ForeignKey(to='core.business',on_delete=models.CASCADE)),('client',models.ForeignKey(to='core.client',null=True,blank=True,on_delete=models.PROTECT)),('day',models.DateField(default=timezone.localdate)),('token',models.CharField(max_length=36,unique=True)),('returned_on',models.DateField(null=True,blank=True))]),
        migrations.AddField('retailsale','returned_on',models.DateField(null=True,blank=True)),
        migrations.AddField('retailsale','receipt',models.ForeignKey(to='core.retailreceipt',null=True,blank=True,on_delete=models.PROTECT,related_name='lines')),
        migrations.CreateModel(name='RetailPayment',fields=[('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),('receipt',models.ForeignKey(to='core.retailreceipt',on_delete=models.CASCADE,related_name='payments')),('amount',models.DecimalField(max_digits=14,decimal_places=2)),('day',models.DateField(default=timezone.localdate)),('method',models.CharField(max_length=12,choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод'),('legacy','Не указан')])),('token',models.CharField(max_length=36,unique=True))]),
    ]
