from pathlib import Path
import shutil
root=Path(__file__).resolve().parent
changes={}
def patch(name,fn):
    p=root/name;s=p.read_text(encoding='utf-8');n=fn(s)
    if n!=s:changes[p]=n
def rep(s,a,b):
    if b in s:return s
    if a not in s:raise RuntimeError('Missing expected text: '+a)
    return s.replace(a,b,1)
model='''

class Staff(models.Model):
    business=models.ForeignKey(Business,on_delete=models.CASCADE,related_name='staff')
    name=models.CharField('Имя сотрудника',max_length=120)
    services=models.ManyToManyField(Service,verbose_name='Услуги',blank=True)
    active=models.BooleanField('Активен',default=True)
    def __str__(self):return self.name

class Booking(models.Model):
    business=models.ForeignKey(Business,on_delete=models.CASCADE,related_name='bookings')
    client=models.ForeignKey(Client,on_delete=models.PROTECT,related_name='bookings',verbose_name='Клиент')
    service=models.ForeignKey(Service,on_delete=models.PROTECT,verbose_name='Услуга')
    staff=models.ForeignKey(Staff,on_delete=models.PROTECT,verbose_name='Сотрудник')
    start=models.DateTimeField('Дата и время')
    end=models.DateTimeField()
    duration=models.PositiveIntegerField()
    price=models.DecimalField(max_digits=10,decimal_places=2)
    status=models.CharField('Статус',max_length=12,choices=[('planned','Ожидается'),('done','Завершена'),('cancelled','Отменена')],default='planned')
    class Meta:
        ordering=['start','pk']
'''
patch('core/models.py',lambda s:s if 'class Booking(' in s else s+model)
patch('core/views.py',lambda s:rep(rep(s,'from .clients import client_context','from .clients import client_context\nfrom .bookings import booking_context'),"**client_context(request, business),","**client_context(request, business),\n        **booking_context(request, business),"))
patch('config/urls.py',lambda s:s if 'core.booking_urls' in s else s+'\nfrom django.urls import include, path\nurlpatterns += [path("bookings/", include("core.booking_urls"))]\n')
patch('templates/home.html',lambda s:rep(rep(rep(s,'<div class="panel" data-panel="bookings" hidden><section><h1>Записи</h1><p>Календарь и управление визитами появятся в следующем обновлении.</p></section></div>',"{% include 'bookings_panel.html' %}"),'{% if label == "Всего клиентов" %}','{% if label == "Записи сегодня" %}<strong>{{ today_count }}</strong>{% elif label == "Выручка сегодня" %}<strong>{{ today_revenue }} ₽</strong>{% elif label == "Всего клиентов" %}'),'<div class="empty"><span>◷</span><strong>Модуль в разработке</strong><p>Здесь будет расписание ваших клиентов.</p></div>',"{% for b in upcoming %}<p>{{ b.start|date:'d.m.Y H:i' }} · {{ b.client.name }} · {{ b.service.name }}</p>{% empty %}<p>Нет ближайших записей.</p>{% endfor %}"))
patch('templates/client_detail.html',lambda s:rep(s,'<p>Будет доступна после подключения записей.</p>',"{% for b in client.bookings.all %}<p>{{ b.start|date:'d.m.Y' }} · {{ b.service.name }} · {{ b.get_status_display }} · {{ b.price }} ₽</p>{% empty %}<p>Записей пока нет.</p>{% endfor %}"))
patch('templates/base.html',lambda s:s.replace('v0.4','v0.5').replace('20261207-4','20261207-5'))
patch('static/style.css',lambda s:s if '/* v0.5 */' in s else s+'\n/* v0.5 */\n.booking-days{display:flex;justify-content:space-between;align-items:center;margin-bottom:16px}select{width:100%;padding:12px;border:1px solid #ddd;border-radius:12px;background:white} .errorlist{color:#a22}\n')
# Preserve history when deleting linked clients or services; return a clear response instead of a server error.
for name,needle in [('core/clients.py','get_object_or_404(Client, pk=pk, business__owner=request.user).delete()'),('core/services.py','')]:
    if needle:patch(name,lambda s:rep(s,needle,"obj = get_object_or_404(Client, pk=pk, business__owner=request.user)\n    if obj.bookings.exists():\n        from django.http import HttpResponse\n        return HttpResponse('Нельзя удалить клиента с историей записей.', status=409)\n    obj.delete()"))
patch('core/services.py',lambda s:rep(s,'get_object_or_404(Service, pk=pk, business__owner=request.user).delete()',"obj = get_object_or_404(Service, pk=pk, business__owner=request.user)\n    if obj.booking_set.exists():\n        from django.http import HttpResponse\n        return HttpResponse('Нельзя удалить услугу с историей записей. Отключите её.', status=409)\n    obj.delete()"))
for p,s in changes.items():
    if p.suffix=='.py':compile(s,str(p),'exec')
for p,s in changes.items():
    backup=p.with_suffix(p.suffix+'.v04.bak')
    if not backup.exists():shutil.copy2(p,backup)
    p.write_text(s,encoding='utf-8')
print('Slotix v0.5 updated')
