from uuid import uuid4
from django.utils import timezone
from .models import Notification


PREFERENCES = {
    'new': 'notify_new',
    'changed': 'notify_changes',
    'cancelled': 'notify_changes',
    'hour': 'notify_hour',
    'day': 'notify_day',
}
HEADINGS = {
    'new': '🔔 Новая онлайн-запись',
    'changed': '📅 Запись изменена',
    'cancelled': '❌ Запись отменена',
    'hour': '⏰ Напоминание: запись в течение часа',
    'day': '⏰ Напоминание: запись в течение суток',
}


def enqueue(booking, kind):
    if not getattr(booking.business, PREFERENCES[kind]):
        return
    start = timezone.localtime(booking.start)
    end = timezone.localtime(booking.end)
    key = f'{booking.pk}:{kind}:{booking.start.isoformat()}' if kind in ('hour', 'day') else uuid4().hex
    message = '\n'.join([
        HEADINGS[kind],
        booking.business.name,
        f'Клиент: {booking.display_client}',
        f'Телефон: {booking.display_phone or "—"}',
        f'Услуга: {booking.display_service}',
        f'Сотрудник: {booking.staff.name if booking.staff_id else "—"}',
        f'Дата: {start:%d.%m.%Y}',
        f'Время: {start:%H:%M}–{end:%H:%M}',
        f'Стоимость: {booking.price} ₽',
    ])
    Notification.objects.get_or_create(key=key, defaults={
        'business': booking.business, 'booking': booking,
        'kind': kind, 'message': message[:4000],
    })
