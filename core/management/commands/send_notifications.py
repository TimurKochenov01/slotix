import asyncio
import os
import time
from datetime import timedelta

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.models import Booking, Notification
from core.notifications import enqueue, PREFERENCES


async def deliver(chat_id, message):
    session = AiohttpSession(proxy=os.getenv('BOT_PROXY') or None)
    async with Bot(token=settings.BOT_TOKEN, session=session) as bot:
        await bot.send_message(chat_id=chat_id, text=message, request_timeout=15)


class Command(BaseCommand):
    help = 'Отправка уведомлений Slotix. Запускайте только один экземпляр.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')

    def handle(self, *args, **options):
        if not settings.BOT_TOKEN:
            raise CommandError('BOT_TOKEN не задан.')
        self.stdout.write('Slotix: уведомления запущены.')
        try:
            while True:
                self.process()
                if options['once']:
                    break
                time.sleep(30)
        except KeyboardInterrupt:
            self.stdout.write('Уведомления остановлены.')

    def process(self):
        now = timezone.now()
        bookings = Booking.objects.filter(status='planned', start__gt=now, start__lte=now + timedelta(hours=24)).select_related('business', 'client', 'staff', 'service')
        for booking in bookings:
            remaining = booking.start - now
            if remaining <= timedelta(hours=1):
                enqueue(booking, 'hour')
            elif remaining > timedelta(hours=1):
                enqueue(booking, 'day')
        pending = Notification.objects.filter(sent_at__isnull=True, attempts__lt=5, next_attempt__lte=now).select_related('business__owner', 'booking').order_by('pk')[:100]
        for item in pending:
            username = item.business.owner.username
            stale = item.kind in ('hour', 'day') and (
                item.booking.status != 'planned' or item.booking.start <= now or
                item.key != f'{item.booking_id}:{item.kind}:{item.booking.start.isoformat()}'
            )
            if stale or not getattr(item.business, PREFERENCES[item.kind]) or not (username.startswith('tg_') and username[3:].isdigit()):
                item.attempts = 5
                item.save(update_fields=['attempts'])
                continue
            try:
                asyncio.run(deliver(int(username[3:]), item.message))
            except Exception as exc:
                item.attempts += 1
                item.next_attempt = timezone.now() + timedelta(minutes=2 ** item.attempts)
                item.save(update_fields=['attempts', 'next_attempt'])
                self.stderr.write(f'Уведомление {item.pk}: {type(exc).__name__}')
            else:
                item.sent_at = timezone.now()
                item.save(update_fields=['sent_at'])
                self.stdout.write(f'Отправлено: {item.pk}')
