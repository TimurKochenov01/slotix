from django.db import migrations, models
import django.db.models.deletion as deletion
import django.core.validators as validators
import django.utils.timezone as timezone

def fk(to, **kw): return models.ForeignKey(to=to, on_delete=kw.pop('on_delete', deletion.CASCADE), **kw)
def pk(): return ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID'))
def name(): return ('name', models.CharField(max_length=120))
def business(): return ('business', fk('core.business'))
class Migration(migrations.Migration):
    dependencies=[('core','0017_independent_booking')]
    operations=[
        migrations.CreateModel(name='RetailSale', fields=[pk(),business(),('product',fk('core.stockproduct',on_delete=deletion.PROTECT)),('client',fk('core.client',on_delete=deletion.PROTECT,null=True,blank=True)),('quantity',models.PositiveIntegerField(validators=[validators.MinValueValidator(1)])),('price',models.DecimalField(max_digits=10,decimal_places=2,validators=[validators.MinValueValidator(0)])),('unit_cost',models.DecimalField(max_digits=10,decimal_places=2,default=0)),('day',models.DateField(default=timezone.localdate)),('returned',models.BooleanField(default=False))]),
        migrations.CreateModel(name='Vehicle',fields=[pk(),business(),name(),('client',fk('core.client',on_delete=deletion.PROTECT)),('vin',models.CharField(max_length=17,blank=True)),('plate',models.CharField(max_length=30,blank=True)),('mileage',models.PositiveIntegerField(default=0))]),
        migrations.CreateModel(name='Room',fields=[pk(),business(),name(),('capacity',models.PositiveIntegerField(default=1,validators=[validators.MinValueValidator(1)])),('equipment',models.TextField(blank=True,max_length=1000))]),
        migrations.CreateModel(name='Project',fields=[pk(),business(),name(),('order',fk('core.workorder',on_delete=deletion.PROTECT)),('deadline',models.DateField(null=True,blank=True)),('stage',models.CharField(max_length=120,blank=True))]),
        migrations.CreateModel(name='ProjectTask',fields=[pk(),('project',fk('core.project',related_name='tasks')),name(),('done',models.BooleanField(default=False))]),
    ]
