from pathlib import Path
import shutil
root = Path(__file__).resolve().parent
changes = {}
def patch(name, fn):
    p = root / name
    old = p.read_text(encoding='utf-8')
    new = fn(old)
    if new != old: changes[p] = new

def replace(s, a, b):
    if b in s: return s
    if a not in s: raise RuntimeError('Unexpected file content: '+a)
    return s.replace(a,b,1)
model = '''

class Client(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='clients')
    name = models.CharField('Имя клиента', max_length=120)
    phone = models.CharField('Телефон', max_length=40, blank=True)
    telegram = models.CharField('Telegram', max_length=100, blank=True)
    notes = models.TextField('Заметки', max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-created_at', '-pk']
    def __str__(self): return self.name
'''
patch('core/models.py', lambda s: s if 'class Client(' in s else s+model)
patch('core/views.py', lambda s: replace(replace(s,'from .models import Business','from .models import Business\nfrom .clients import client_context'),"'stat_labels':", "**client_context(request, business),\n        'stat_labels':"))
patch('config/urls.py', lambda s: s if 'core.client_urls' in s else s+'\nfrom django.urls import include, path\nurlpatterns += [path("clients/", include("core.client_urls"))]\n')
patch('templates/home.html', lambda s: replace(replace(s,'<div class="panel" data-panel="clients" hidden><section><h1>Клиенты</h1><p>База клиентов пока недоступна.</p></section></div>',"{% include 'clients_panel.html' %}"),'{% if label == "Активные услуги" %}','{% if label == "Всего клиентов" %}<strong>{{ client_count }}</strong><small>В вашей базе</small>{% elif label == "Активные услуги" %}'))
patch('templates/base.html', lambda s: s.replace('v0.3','v0.4').replace('style.css?v=20261207-3','style.css?v=20261207-4'))
patch('core/services.py', lambda s: replace(s,"fields = ['name', 'description', 'price', 'duration', 'active']", "fields = ['name', 'description', 'price', 'duration', 'active']\n        widgets = {'description': forms.Textarea(attrs={'rows': 3})}"))
css='''\n/* Slotix v0.4 */
textarea{height:100px;min-height:80px}.client-search{display:flex;gap:8px;margin:12px 0 18px}.client-search input{min-width:0}.client-search button{width:auto;padding:12px}.client-card{display:flex;align-items:center;gap:12px;background:white;border:1px solid #ececf4;border-radius:18px;padding:16px;margin-bottom:10px;color:inherit;text-decoration:none}.client-card small{display:block;margin-top:5px}.client-avatar{display:inline-grid;place-items:center;flex:none;width:44px;height:44px;border-radius:50%;background:#eae4ff;color:var(--accent);font-weight:700}.client-arrow{margin-left:auto;color:#777986;font-size:24px}.client-delete{background:#fff0f0;color:#a22}
'''
patch('static/style.css', lambda s: s if '/* Slotix v0.4 */' in s else s+css)
for p,s in changes.items():
    if p.suffix=='.py': compile(s,str(p),'exec')
for p,s in changes.items():
    backup=p.with_suffix(p.suffix+'.v03.bak')
    if not backup.exists(): shutil.copy2(p,backup)
    p.write_text(s,encoding='utf-8')
print('Slotix v0.4 updated')
