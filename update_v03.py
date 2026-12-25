from pathlib import Path
import shutil
root=Path(__file__).resolve().parent
changes={}
p=root/'core/views.py';s=p.read_text(encoding='utf-8');needle="'stat_labels':";assert needle in s, 'Unexpected views.py; contact support'
if "'active_services':" not in s: changes[p]=s.replace(needle,"'active_services': business.services.filter(active=True).count() if business else 0,\n        "+needle,1)
p=root/'config/urls.py';s=p.read_text(encoding='utf-8');assert 'urlpatterns' in s
if 'core.service_urls' not in s: changes[p]=s+'\nfrom django.urls import include, path\nurlpatterns += [path("services/", include("core.service_urls"))]\n'
for p,s in changes.items():
    backup=p.with_suffix(p.suffix+'.v02.bak')
    if not backup.exists(): shutil.copy2(p,backup)
    p.write_text(s,encoding='utf-8')
print('Slotix v0.3 routes and dashboard updated')
