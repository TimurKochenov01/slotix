"""Translate common Russian settings requests into the same actions as model plans."""
import re
from .ai_settings_commands import normalize,resolve,ALIASES
from .ai_configuration import catalog
from .business_presets import TABLES
from .navigation import all_choices
from .models import CUSTOM_FIELD_TYPES

ALIASES.update({'продажи':'sales','продажу товаров':'sales','продажу':'sales',
    'заказы':'workorders','почасовую аренду':'hourly','аренду':'hourly',
    'доставку':'preset:delivery','расходные материалы':'services.materials',
    'производство':'stockdocs','закупки':'stockdocs','заказ наряды':'orders',
    'напоминания за час':'notify_hour','напоминания за сутки':'notify_day',
    'онлайн запись':'online','график сотрудников':'staff.schedules',
    'уведомления о новых записях':'notify_new','уведомления об изменениях':'notify_changes'})
AREAS={'side':'Боковое меню','pins':'Избранное и нижняя панель','home':'Главная страница'}
ZONE=r'(?:боков\w* (?:меню|панел\w*)|лев\w* меню|нижн\w* (?:меню|панел\w*)|избранн\w*|главн\w*(?: страниц\w*)?)'
STYLE={'density':{'compact':'Компактная плотность','normal':'Обычная плотность'},
       'canvas':{'gray':'Светлый фон','warm':'Тёплый фон','tint':'Фон в тон основного цвета'},
       'shape':{'round':'Скруглённые углы','square':'Строгие углы'},
       'dock':{'off':'Скрыть нижнюю панель','on':'Показать нижнюю панель'}}
KINDS={normalize(label):k for k,label in CUSTOM_FIELD_TYPES}
KINDS.update({'текст':'text','сумма':'money','деньги':'money','цена':'money','число':'number','заказ':'order','да нет':'boolean'})

def registry(b):
    items=catalog(b)
    labels={k:l for k,l,_ in all_choices(b)}
    for k,v in items.items():
        if k in labels: v['display']=labels[k]
    installed={s.template_key:s.nav_key for s in b.custom_sections.filter(archived=False)}
    for k,t in TABLES.items():
        ref='preset:'+k
        if ref in installed:
            items[installed[ref]]['template']=t['name']
        elif not any('.' not in key and normalize(x['label'])==normalize(t['name']) for key,x in items.items()):
            items[ref]=dict(label=t['name'],enabled=False,ready=True)
    return items

def lookup(b,name):
    items=registry(b)
    if not isinstance(name,str) or not name.strip(): raise ValueError('Укажите название раздела.')
    name=name.strip(' "«»')
    if name in items:return name
    n=normalize(name)
    n=re.sub(r'^(раздел|модуль|функцию|кнопку|вкладку|таблицу|настройку) ','',n)
    if n=='доставку': n='доставка'
    if n in ('главная','главную','еще','настройки crm','slotix ai'):
        raise ValueError('Это системная кнопка. Выберите обычный раздел CRM.')
    found={k for k,v in items.items() if any(normalize(v.get(a,''))==n for a in ('display','label','template'))}
    if any('.' not in x for x in found):found={x for x in found if '.' not in x}
    if len(found)>1: raise ValueError('Совпадают несколько разделов. Укажите код из списка настроек: '+', '.join(sorted(found)))
    code=next(iter(found),None) or resolve(items,n)
    if not code:
        raise ValueError('Не нашёл «'+name[:90]+'». Проверьте название или напишите «Создай раздел '+name[:70]+'».')
    return code

def area(word):
    if not word:return ''
    return 'home' if word.startswith('глав') else 'side' if word.startswith(('бок','лев')) else 'pins'

def command(**args):
    return [dict(action='crm_control',args=args)]

def parse(b,text):
    raw=re.sub(r'\s+',' ',text.strip().rstrip(' .!?')).replace('«','"').replace('»','"')
    raw=re.sub(r'^(?:пожалуйста,? |можешь |прошу )','',raw,flags=re.I)
    n=raw.casefold().replace('ё','е')
    if re.fullmatch(r'(?:.*[,.] )?(?:оставь|оставить|мне нужны|включи) только (?:разделы )?заказы и финансы',n):
        return command(op='solo_orders')
    if re.fullmatch(r'(?:включи |установи )?(?:режим )?"?без клиентов"?|(?:убери|отключи) (?:раздел )?"?клиенты"?',n):
        return command(op='contact_mode',value='off')
    if re.fullmatch(r'(?:включи |установи )?(?:режим )?"?(?:простой|ручной) ввод(?: имени| клиентов| имени клиента)?(?: без базы)?"?',n):
        return command(op='contact_mode',value='manual')
    if n in ('включи клиентскую базу','включи базу клиентов'):return command(op='contact_mode',value='base')
    m=re.fullmatch(r'переименуй раздел (.+?) в (.+)',raw,re.I)
    if m:return command(op='rename',name=m[1].strip('"'),value=m[2].strip('"'))
    m=re.fullmatch(r'переименуй поле (.+?) в разделе (.+?) (?:в|на) (.+)',raw,re.I)
    if m:return command(op='layout',change='label',name=m[2].strip('"'),field=m[1].strip('"'),value=m[3].strip('"'))
    m=re.fullmatch(r'(скрой|покажи|сделай обязательным|сделай необязательным) поле (.+?) в разделе (.+)',n)
    if m:return command(op='layout',change={'скрой':'hide','покажи':'show','сделай обязательным':'required','сделай необязательным':'optional'}[m[1]],name=m[3],field=m[2])
    combined=re.fullmatch(r'(?:включи|подключи|создай) (.+?) и (?:добавь|выведи|закрепи)(?: его| ее| их)? (?:на|в) ('+ZONE+')',n)
    if combined:
        name=combined[1]
        prefix=[]
        if n.startswith('создай'):
            name=re.sub(r'^(?:раздел|таблицу) ','',name).strip('"')
            prefix=command(op='create',name=name)
        return prefix+command(op='show',area=area(combined[2]),name=name)
    replace=re.fullmatch(r'замени (.+?) на (.+?) (?:в|на) ('+ZONE+')',n)
    if replace:return command(op='replace',name=replace[1],other=replace[2],area=area(replace[3]))
    if n in ('отмени последнее изменение настроек','верни предыдущие настройки','откати настройки'):
        return command(op='undo')
    if n in ('включи все модули','включи все функции','подключи все модули'):
        return [dict(action='settings_change',args=dict(changes={k:True for k,v in catalog(b).items()
                if v['ready'] and ('.' not in k or 'функции' in n)}))]
    m=re.fullmatch(r'(?:включи|подключи|настрой) (?:все )?(?:функции|модули)(?:,? необходимые)? для (?:работы )?(.+)',n)
    if m:
        from .business_presets import PRESETS
        aliases={'кофейни':'cafe','кафе':'cafe','кофейня':'cafe','салона красоты':'beauty','автосервиса':'auto','фитнес клуба':'fitness',
                 'магазина':'retail','школы':'education','строительства':'construction','недвижимости':'realestate','производства':'manufacturing',
                 'доставки':'logistics','разработки':'it','фотостудии':'photo','ремонтной мастерской':'repair','агентства':'agency','частного специалиста':'solo'}
        code=aliases.get(normalize(m[1])) or next((k for k,v in PRESETS.items() if normalize(v['label'])==normalize(m[1])),None)
        if not code:raise ValueError('Уточните тип бизнеса. Напишите «Покажи конфигурации бизнеса».')
        return [dict(action='constructor_apply',args=dict(template=code))]
    m=re.fullmatch(r'(добавь|убери|скрой|покажи) (?:на главной|на главную|с главной)?\s*виджет (?:раздела )?(.+?)(?: (?:на главную|с главной|на главной))?',n)
    if m:return command(op='widget',name=m[2],metric='' if m[1] in ('убери','скрой') else 'count')
    m=re.fullmatch(r'выведи сумму поля (.+?) из раздела (.+?) на главную',n)
    if m:return command(op='widget',name=m[2],metric=m[1])
    for k,opts in STYLE.items():
        for v,label in opts.items():
            if n==label.casefold().replace('ё','е'):return command(op='style',key=k,value=v)
    for pattern,k,v in [
        (r'(сделай|включи) (?:интерфейс (?:более )?компактным|компактный (?:режим|интерфейс))','density','compact'),
        (r'(?:верни|включи) (?:обычный интерфейс|обычную плотность)','density','normal'),
        (r'(?:скрой|убери|отключи) нижнюю панель(?: на телефоне)?','dock','off'),
        (r'(?:покажи|верни|включи) нижнюю панель(?: на телефоне)?','dock','on'),
        (r'(?:скругли углы карточек|сделай углы скругленными)','shape','round'),
        (r'(?:сделай углы строгими|убери скругление)','shape','square')]:
        if re.fullmatch(pattern,n):return command(op='style',key=k,value=v)
    m=re.fullmatch(r'(?:сделай|измени|поставь|установи) (?:фон (?:на )?)?(теплый|теплым|светлый|светлым|в тон основного цвета)(?: фон)?',n)
    if m:return command(op='style',key='canvas',value='warm' if m[1].startswith('т') else 'gray' if m[1].startswith('с') else 'tint')
    m=re.fullmatch(r'(?:измени|поменяй|установи|сделай) (?:основной )?цвет(?: crm| интерфейса)? (?:на )?(.*)',n)
    if m:
        colors={'синий':'#2563EB','зеленый':'#059669','красный':'#DC2626','фиолетовый':'#6554E8','оранжевый':'#EA580C','розовый':'#DB2777','черный':'#111827'}
        return [dict(action='settings_change',args=dict(color=colors.get(m[1],m[1])))]
    m=re.fullmatch(r'(?:переименуй (?:crm|бизнес) в|(?:измени|поменяй|установи) (название|описание) (?:crm|бизнеса)(?: на)?) (.+)',raw,re.I)
    if m:return command(op='profile',key='description' if (m[1] or '').lower()=='описание' else 'name',value=m[2].strip('"'))
    m=re.fullmatch(r'(?:добавь|создай) поле (.+?) (?:в|для) (?:раздел(?:е|а)? |таблиц[уеы] )?(.+)',raw,re.I)
    if m:
        name=m[1].strip('"')
        parts=re.split(r'\s*(?::| тип(?:а)? )\s*',name,maxsplit=1)
        kind=KINDS.get(normalize(parts[1])) if len(parts)>1 else ('money' if re.search('стоимост|цен[ау]|сумм',name,re.I) else 'text')
        if not kind:raise ValueError('Уточните тип поля, например «Сумма», «Текст» или «Число».')
        return command(op='field',name=m[2].strip('"'),field=('Стоимость доставки' if normalize(parts[0])=='стоимости доставки' else parts[0].strip('"')),kind=kind)
    m=re.fullmatch(r'(?:создай|добавь) (?:новый |новую |пользовательский )?(?:раздел|таблицу) (.+?) с полями(?:\s*:)? (.+)',raw,re.I)
    if m:
        fields=[]
        for part in re.split(r'[,;]',m[2]):
            pair=part.strip().split(':',1)
            kind=KINDS.get(normalize(pair[1])) if len(pair)>1 else 'text'
            if not kind:raise ValueError('Уточните тип поля '+pair[0])
            fields.append(dict(name=pair[0].strip(' "'),kind=kind,code='field_'+str(len(fields)+1)))
        return [dict(action='constructor_create',args=dict(name=m[1].strip('"'),fields=fields))]
    m=re.fullmatch(r'(?:поменяй|переставь|поменять) местами (.+?) и (.+?)(?: (?:в|на) ('+ZONE+'))?',n)
    if m:return command(op='swap',name=m[1],other=m[2],area=area(m[3]))
    m=re.fullmatch(r'(?:перемести|поставь|передвинь) (.+?) (?:в|на) ('+ZONE+r') на (\d+)(?:[- ]?(?:е|ю|ое|ую))?(?: место| позицию)?',n)
    if m:return command(op='move',name=m[1],area=area(m[2]),position=int(m[3]))
    m=re.fullmatch(r'(?:установи|настрой|сделай) ('+ZONE+r')\s*:\s*(.+)',n)
    if m:return command(op='set',area=area(m[1]),names=[x.strip() for x in m[2].split(',')])
    m=re.fullmatch(r'(добавь|выведи|покажи|закрепи|верни|убери|скрой|удали|открепи|перенеси) (?:в|из|на|с) ('+ZONE+r') (.+)',n)
    if m:verb,zone,name=m.groups()
    else:
        m=re.fullmatch(r'(добавь|выведи|покажи|закрепи|верни|убери|скрой|удали|открепи|перенеси) (.+?) (?:в|из|на|с) ('+ZONE+')',n)
        if m:verb,name,zone=m.groups()
    if m:
        return command(op='hide' if verb in ('убери','скрой','удали','открепи') else 'show',area=area(zone),name=name)
    m=re.fullmatch(r'(?:создай|добавь) (?:новый |новую |пользовательский )?(?:раздел|таблицу) (.+)',raw,re.I)
    if m:
        return command(op='create',name=m[1].strip('"'))
    if n in ('хочу продавать товары','хочу продавать товары со склада','включи продажу товаров со склада'):
        return command(op='enable',name='sales')
    m=re.fullmatch(r'(включи|отключи|подключи|выключи|активируй|деактивируй|включить|отключить|подключить|выключить) (.+)',n)
    if m and not m[2].startswith('конфигурацию '):
        op='disable' if m[1].startswith(('откл','выкл','деакт')) else 'enable'
        try:lookup(b,m[2]); parts=[m[2]]
        except ValueError:parts=re.split(r',\s*| и | а также ',m[2])
        return [dict(action='crm_control',args=dict(op=op,name=x)) for x in parts]
