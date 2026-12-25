"""Single overlap rule for the existing CRM scheduling paths."""
from django.db.models import Q
from django.utils import timezone
from .models import Booking, GroupSession, FieldVisit, RentalSession, RentalReservation, RepairOrder


def staff_busy(business, staff, start, end, *, booking=None, group=None, visit=None):
    scope = dict(business=business, start__lt=end, end__gt=start)
    from .modules import feature_enabled
    from datetime import timedelta
    gap=timedelta(minutes=business.module_preferences.get('_buffer',15) if feature_enabled(business,'bookings','buffer') else 0)
    scope.update(start__lt=end+gap,end__gt=start-gap)
    bookings = Booking.objects.filter(**scope).exclude(status='cancelled').exclude(pk=booking)
    groups = GroupSession.objects.filter(**scope).exclude(status='cancelled').exclude(pk=group)
    visits = FieldVisit.objects.filter(**scope).exclude(status='cancelled').exclude(pk=visit)
    if staff:
        bookings = bookings.filter(Q(staff=staff) | Q(staff__isnull=True))
        groups = groups.filter(trainer=staff)
        visits = visits.filter(staff=staff)
    return bookings.exists() or groups.exists() or visits.exists()


def room_busy(business, room, start, end=None, *, group=None, rental=None, reservation=None, repair=None):
    if not room:
        return False
    groups = GroupSession.objects.filter(business=business, room=room, end__gt=start).exclude(status='cancelled').exclude(pk=group)
    holds = RentalReservation.objects.filter(business=business, room=room, status='planned', end__gt=start).exclude(pk=reservation)
    rentals = RentalSession.objects.filter(business=business,room=room).exclude(pk=rental)
    if end:
        groups = groups.filter(start__lt=end)
        holds = holds.filter(start__lt=end)
        rentals = rentals.filter(started__lt=end)
    # The expected finish can be used for future reservations; overdue and
    # open-ended rentals occupy the room until actually stopped.
    now = timezone.now()
    rentals = rentals.filter(Q(ended__gt=start) | (Q(ended__isnull=True) &
        (Q(planned_end__isnull=True) | Q(planned_end__lte=now) | Q(planned_end__gt=start))))
    return (groups.exists() or holds.exists() or rentals.exists() or
            RepairOrder.objects.filter(business=business,post=room,status='work').exclude(pk=repair).exists())


def validate_group(session):
    if session.end <= session.start:
        raise ValueError('Окончание должно быть позже начала.')
    if session.room_id and session.capacity > session.room.capacity:
        raise ValueError('Лимит превышает вместимость помещения.')
    from .modules import feature_enabled
    from .availability import fits_schedule
    if feature_enabled(session.business,'staff','schedules') and not fits_schedule(session.trainer,session.start,session.end):
        raise ValueError('Занятие вне рабочего графика тренера.')
    if staff_busy(session.business,session.trainer,session.start,session.end,group=session.pk):
        raise ValueError('Тренер уже занят записью, выездом или занятием.')
    if session.room_id and room_busy(session.business,session.room,session.start,session.end,group=session.pk):
        raise ValueError('Помещение уже занято или забронировано.')
