from django.db import migrations, models
from django.db.models import deletion
from django.core.validators import MinValueValidator
from django.utils import timezone

def pk(): return ('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID'))
def fk(name, **kwargs): return models.ForeignKey('core.'+name,on_delete=kwargs.pop('on_delete',deletion.PROTECT),**kwargs)
def money(): return models.DecimalField(max_digits=10,decimal_places=2,validators=[MinValueValidator(0)])
class Migration(migrations.Migration):
    dependencies=[('core','0018_extended_modules')]
    operations=[
        migrations.CreateModel(name='ClientPass',fields=[pk(),('business',fk('business',on_delete=deletion.CASCADE)),('client',fk('client')),('name',models.CharField(max_length=120)),('remaining',models.PositiveIntegerField(validators=[MinValueValidator(1)])),('price',money()),('day',models.DateField(default=timezone.localdate)),('expiry',models.DateField(null=True,blank=True)),('frozen',models.BooleanField(default=False))]),
        migrations.CreateModel(name='PassAttendance',fields=[pk(),('subscription',fk('clientpass',on_delete=deletion.CASCADE,related_name='attendance')),('day',models.DateTimeField(auto_now_add=True))]),
        migrations.CreateModel(name='RentalSession',fields=[pk(),('business',fk('business',on_delete=deletion.CASCADE)),('room',fk('room')),('client',fk('client',null=True,blank=True)),('rate',money()),('started',models.DateTimeField(default=timezone.now)),('ended',models.DateTimeField(null=True,blank=True)),('amount',models.DecimalField(max_digits=12,decimal_places=2,default=0))]),
    ]
