"""Ограничение частоты запросов в локальной среде разработки."""
import hashlib
import time

from django.core.cache import cache
from django.http import HttpResponse


def rate_limit(request, scope, limit, seconds=60):
    # Не доверяем произвольному X-Forwarded-For от клиента.
    address = request.META.get('REMOTE_ADDR', 'unknown')
    identity = hashlib.sha256(address.encode()).hexdigest()
    key = f'slotix:{scope}:{identity}:{int(time.time()) // seconds}'
    if cache.add(key, 1, timeout=seconds):
        count = 1
    else:
        try:
            count = cache.incr(key)
        except ValueError:
            cache.add(key, 1, timeout=seconds)
            count = 1
    if count > limit:
        response = HttpResponse('Слишком много запросов. Попробуйте позже.', status=429)
        response['Retry-After'] = str(seconds)
        return response
    return None
