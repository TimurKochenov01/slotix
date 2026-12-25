"""Расчёт свободного времени в часовом поясе бизнеса (Москва)."""
from datetime import datetime, timedelta, time

from django.utils import timezone

from .models import Booking, StaffSchedule, GroupSession, FieldVisit
from django.db.models import Q


def working_intervals(staff, day):
    from .modules import feature_enabled
    if not staff.active:
        return []
    if not feature_enabled(staff.business, "staff", "schedules"):
        return [(timezone.make_aware(datetime.combine(day, time(9))), timezone.make_aware(datetime.combine(day, time(18))))]
    schedule = StaffSchedule.objects.filter(staff=staff, weekday=day.weekday()).first()
    if not schedule or not schedule.is_working:
        return []
    def local(value):
        return timezone.make_aware(datetime.combine(day, value))
    start, end = local(schedule.start_time), local(schedule.end_time)
    if schedule.break_start and schedule.break_end:
        return [(start, local(schedule.break_start)), (local(schedule.break_end), end)]
    return [(start, end)]


def fits_schedule(staff, start, end):
    start = timezone.localtime(start)
    return any(a <= start and end <= b for a, b in working_intervals(staff, start.date()))


def free_slots(staff, day, duration, exclude_pk=None):
    if duration < 1:
        return []
    intervals = working_intervals(staff, day)
    busy = list(Booking.objects.filter(business=staff.business, start__date__lte=day, end__date__gte=day).filter(Q(staff=staff)|Q(staff__isnull=True))
                .exclude(status='cancelled').exclude(pk=exclude_pk).values_list('start', 'end'))
    busy += list(GroupSession.objects.filter(business=staff.business,trainer=staff,start__date__lte=day,end__date__gte=day).exclude(status="cancelled").values_list("start","end"))
    busy += list(FieldVisit.objects.filter(business=staff.business,staff=staff,start__date__lte=day,end__date__gte=day).exclude(status="cancelled").values_list("start","end"))
    result = []
    from .modules import feature_enabled
    gap=timedelta(minutes=staff.business.module_preferences.get('_buffer',15) if feature_enabled(staff.business,'bookings','buffer') else 0)
    busy=[(a-gap,b+gap) for a,b in busy]
    length = timedelta(minutes=duration)
    for start, end in intervals:
        while start + length <= end:
            if start >= timezone.now() and not any(a < start + length and b > start for a, b in busy):
                result.append(start.strftime('%H:%M'))
            start += timedelta(minutes=15)
    return result
