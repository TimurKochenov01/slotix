from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from core.models import Business
from core.operations import tick

class Command(BaseCommand):
    help='Создать очередные заказы и напоминания о ТО'
    def handle(self,**kwargs):
        failures=[]
        for b in Business.objects.filter(setup_completed=True).iterator():
            if b.access_active:
                try: tick(b,timezone.localdate())
                except Exception as exc:
                    failures.append(str(b.pk))
                    self.stderr.write(f'{b.pk} — {exc}')
        if failures: raise CommandError('Не обработаны компании '+', '.join(failures))
