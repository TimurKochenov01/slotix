"""Presentation labels only; booking semantics remain unchanged."""
from .workspaces import active_business
import re

LABELS = {'beauty': {'bookings': 'Записи', 'staff': 'Мастера', 'services': 'Услуги', 'today': 'Записи сегодня', 'upcoming': 'Ближайшие записи', 'new_booking': 'Новая запись', 'new_service': 'Добавить услугу', 'new_staff': 'Добавить мастера', 'staff_one': 'Мастер', 'service_one': 'Услуга'}, 'auto': {'bookings': 'Заказы', 'staff': 'Специалисты', 'services': 'Виды работ', 'today': 'Заказы сегодня', 'upcoming': 'Ближайшие заказы', 'new_booking': 'Новый заказ', 'new_service': 'Добавить вид работ', 'new_staff': 'Добавить специалиста', 'staff_one': 'Специалист', 'service_one': 'Вид работ'}, 'rental': {'bookings': 'Бронирования', 'staff': 'Персонал', 'services': 'Тарифы', 'today': 'Бронирования сегодня', 'upcoming': 'Ближайшие бронирования', 'new_booking': 'Новое бронирование', 'new_service': 'Добавить тариф', 'new_staff': 'Добавить сотрудника', 'staff_one': 'Сотрудник', 'service_one': 'Тариф'}, 'education': {'bookings': 'Занятия', 'staff': 'Тренеры', 'services': 'Виды занятий', 'today': 'Занятия сегодня', 'upcoming': 'Ближайшие занятия', 'new_booking': 'Новое занятие', 'new_service': 'Добавить вид занятий', 'new_staff': 'Добавить тренера', 'staff_one': 'Тренер', 'service_one': 'Вид занятий'}, 'solo': {'bookings': 'Записи', 'staff': 'Сотрудники', 'services': 'Услуги', 'today': 'Записи сегодня', 'upcoming': 'Ближайшие записи', 'new_booking': 'Новая запись', 'new_service': 'Добавить услугу', 'new_staff': 'Добавить сотрудника', 'staff_one': 'Сотрудник', 'service_one': 'Услуга'}}

def industry_context(request):
    business = active_business(request)
    from .shell import shell
    layout=shell(business) if business and business.setup_completed and not request.path.startswith(('/public/','/book/','/manage/')) else {}
    return {**layout,'ai_available': bool(business and business.setup_completed), 'industry': LABELS.get(getattr(business, 'business_type', ''), LABELS['solo']), 'crm_theme': theme_color(getattr(business, 'color', ''))}

def theme_color(value):
    return value if isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value) else '#6554E8'
