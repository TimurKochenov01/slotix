from django.db import migrations, models
import django.db.models.deletion

def create(apps,schema_editor):
    # Use backend-specific schema editor for portable table creation.
    from django.db import connection
    class GroupPayment(models.Model):
        participant=models.ForeignKey(apps.get_model('core','GroupParticipant'),on_delete=models.PROTECT)
        amount=models.DecimalField(max_digits=10,decimal_places=2)
        day=models.DateField()
        method=models.CharField(max_length=12)
        token=models.CharField(max_length=64,unique=True)
        class Meta:
            app_label='core'
            db_table='core_group_payment'
    schema_editor.create_model(GroupPayment)

def reverse(apps,schema_editor):
    schema_editor.execute('DROP TABLE core_group_payment')

class Migration(migrations.Migration):
    dependencies=[('core','0032_booking_payments')]
    operations=[migrations.RunPython(create,reverse)]
