from django.db import models
from django.contrib.auth.models import User
from django.core.validators import RegexValidator, MinValueValidator, MaxValueValidator
from django.utils import timezone
from datetime import timedelta

def trial_end():
    return timezone.now() + timedelta(days=14)

class Business(models.Model):
    loyalty_bonus_rate = models.DecimalField(max_digits=5, decimal_places=2, default=1, validators=[MinValueValidator(0)])
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="businesses")
    business_type = models.CharField(max_length=24, blank=True, default="", choices=[("beauty", "Красота и уход"), ("auto", "Автоуслуги"), ("rental", "Почасовая аренда"), ("education", "Спорт и обучение"), ("solo", "Частные специалисты"), ("universal", "Универсальная CRM")])
    module_preferences = models.JSONField(default=dict, blank=True)
    setup_completed = models.BooleanField(default=False)
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True, max_length=80)
    color = models.CharField(max_length=7, default='#6554E8', validators=[RegexValidator('^#[0-9a-fA-F]{6}$')])
    description = models.TextField(blank=True, max_length=500)
    logo = models.FileField(upload_to='logos/', blank=True)
    trial_until = models.DateTimeField(default=trial_end)
    lifetime = models.BooleanField(default=False)
    paid_until = models.DateTimeField(null=True, blank=True, verbose_name="Подписка до")

    @property
    def access_active(self):
        return self.lifetime or self.trial_until > timezone.now() or (
            self.paid_until is not None and self.paid_until > timezone.now()
        )

    @property
    def access_label(self):
        if self.lifetime:
            return "Бессрочный доступ"
        if self.paid_until and self.paid_until > timezone.now():
            return "Подписка активна"
        if self.trial_until > timezone.now():
            return "Пробный период"
        return "Доступ истёк"

    @property
    def access_until(self):
        return max(self.trial_until, self.paid_until or self.trial_until)
    online_booking = models.BooleanField("Разрешить онлайн-запись", default=False)

    notify_new = models.BooleanField('Новые онлайн-записи', default=True)
    notify_changes = models.BooleanField('Перенос и отмена записи', default=True)
    notify_hour = models.BooleanField('Напоминание за 1 час', default=True)
    notify_day = models.BooleanField('Напоминание за 24 часа', default=False)

    def __str__(self):
        return self.name

class Service(models.Model):
    category=models.CharField('Категория',max_length=100,blank=True)
    deposit=models.DecimalField('Предоплата, ₽',max_digits=10,decimal_places=2,default=0,blank=True,validators=[MinValueValidator(0)])
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='services')
    name = models.CharField('Название', max_length=120)
    description = models.TextField('Описание', blank=True, max_length=1000)
    price = models.DecimalField('Стоимость, ₽', max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    duration = models.PositiveIntegerField('Длительность, мин', validators=[MinValueValidator(1)])
    active = models.BooleanField('Активна', default=True)

    def __str__(self):
        return self.name

class Client(models.Model):
    email=models.EmailField(blank=True)
    birthday=models.DateField(null=True,blank=True)
    address=models.CharField(max_length=300,blank=True)
    source=models.CharField(max_length=100,blank=True)
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='clients')
    name = models.CharField('Имя клиента', max_length=120)
    phone = models.CharField('Телефон', max_length=40, blank=True)
    telegram = models.CharField('Telegram', max_length=100, blank=True)
    notes = models.TextField('Заметки', max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    def __str__(self):
        return self.name

class Staff(models.Model):
    commission=models.DecimalField('Процент от услуг',max_digits=5,decimal_places=2,default=0,blank=True,validators=[MinValueValidator(0),MaxValueValidator(100)])
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='staff')
    name = models.CharField('Имя сотрудника', max_length=120)
    services = models.ManyToManyField(Service, verbose_name='Услуги', blank=True)
    active = models.BooleanField('Активен', default=True)

    def __str__(self):
        return self.name

class Booking(models.Model):
    public_origin=models.BooleanField(default=False)
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='bookings')
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name='bookings', verbose_name='Клиент', null=True, blank=True)
    service = models.ForeignKey(Service, on_delete=models.PROTECT, verbose_name='Услуга', null=True, blank=True)
    staff = models.ForeignKey(Staff, on_delete=models.PROTECT, verbose_name='Сотрудник', null=True, blank=True)
    client_name = models.CharField(max_length=120, blank=True)
    client_phone = models.CharField(max_length=40, blank=True)
    service_name = models.CharField(max_length=120, blank=True)

    @property
    def display_client(self):
        return self.client.name if self.client_id else self.client_name

    @property
    def display_service(self):
        return self.service.name if self.service_id else self.service_name

    @property
    def display_phone(self):
        return self.client.phone if self.client_id else self.client_phone

    start = models.DateTimeField('Дата и время')
    end = models.DateTimeField()
    duration = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField('Статус', max_length=12, choices=[('planned', 'Ожидается'), ('done', 'Завершена'), ('cancelled', 'Отменена')], default='planned')

    class Meta:
        ordering = ['start', 'pk']




class StaffSchedule(models.Model):
    WEEKDAYS = [(0, 'Понедельник'), (1, 'Вторник'), (2, 'Среда'), (3, 'Четверг'), (4, 'Пятница'), (5, 'Суббота'), (6, 'Воскресенье')]
    staff = models.ForeignKey(Staff, on_delete=models.CASCADE, related_name='schedule')
    weekday = models.PositiveSmallIntegerField('День недели', choices=WEEKDAYS)
    is_working = models.BooleanField('Рабочий день', default=True)
    start_time = models.TimeField('Начало работы', default='09:00')
    end_time = models.TimeField('Конец работы', default='18:00')
    break_start = models.TimeField('Начало перерыва', null=True, blank=True)
    break_end = models.TimeField('Конец перерыва', null=True, blank=True)

    class Meta:
        ordering = ['weekday']
        unique_together = ['staff', 'weekday']

    def __str__(self):
        return f'{self.staff.name} — {self.get_weekday_display()}'


class Notification(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE)
    key = models.CharField(max_length=160, unique=True)
    kind = models.CharField(max_length=20)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)


class Expense(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='expenses')
    day = models.DateField('Дата')
    title = models.CharField('Назначение', max_length=150)
    amount = models.DecimalField('Сумма, ₽', max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])
    planned = models.BooleanField('Запланированный расход', default=False)

class StockProduct(models.Model):
    unit=models.CharField('Единица измерения',max_length=18,blank=True,default='шт.')
    supplier=models.ForeignKey('Supplier',blank=True,null=True,on_delete=models.SET_NULL,verbose_name='Поставщик')
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='stock_products')
    name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField(default=0)
    cost = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    retail_price = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    minimum = models.PositiveIntegerField(default=0)

    def __str__(self): return self.name

    @property
    def stock_cost(self): return self.quantity * self.cost

    @property
    def stock_value(self): return self.quantity * self.retail_price

class StockMovement(models.Model):
    document_line = models.ForeignKey('StockDocumentLine', on_delete=models.SET_NULL, null=True, blank=True, related_name='movements')
    visit_material = models.ForeignKey('VisitMaterial', on_delete=models.SET_NULL, null=True, blank=True, related_name='stock_movements')
    repair_part = models.ForeignKey('RepairPart', on_delete=models.SET_NULL, null=True, blank=True, related_name='stock_movements')
    product = models.ForeignKey(StockProduct, on_delete=models.CASCADE, related_name='movements')
    delta = models.IntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

class WorkOrder(models.Model):
    extra_values = models.JSONField(default=dict, blank=True)

    @property
    def additional_fields(self):
        return [(f['name'],self.extra_values[f['code']]) for f in
                self.business.module_preferences.get('_order_fields',[])
                if self.extra_values.get(f['code']) not in (None,'')]

    staff = models.ForeignKey(Staff, on_delete=models.PROTECT, null=True, blank=True, verbose_name="Ответственный сотрудник")
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='workorders')
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name='workorders', null=True, blank=True)
    client_name = models.CharField('Имя клиента', max_length=120, blank=True)
    completed_on = models.DateField(null=True, blank=True)
    @property
    def display_client(self):
        return self.client.name if self.client_id else self.client_name
    title = models.CharField('Название заказа', max_length=160)
    price = models.DecimalField('Стоимость, ₽', max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    paid = models.DecimalField('Оплачено, ₽', max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    day = models.DateField('Дата заказа', default=timezone.localdate)
    deadline = models.DateField('Срок выполнения', null=True, blank=True)
    notes = models.TextField('Комментарий', blank=True, max_length=2000)
    revisions = models.PositiveIntegerField('Количество правок', default=0)
    status = models.CharField('Статус', max_length=12, choices=[('new','Новый'),('work','В работе'),('review','На согласовании'),('changes','На правках'),('done','Выполнен'),('cancelled','Отменён')], default='new')
    @property
    def debt(self):
        return self.price - self.paid

class RetailSale(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    product = models.ForeignKey(StockProduct, on_delete=models.PROTECT)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, blank=True)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    day = models.DateField(default=timezone.localdate)
    returned = models.BooleanField(default=False)
    returned_on = models.DateField(null=True, blank=True)
    receipt = models.ForeignKey("RetailReceipt", null=True, blank=True, on_delete=models.PROTECT, related_name="lines")

    @property
    def total(self): return self.quantity * self.price

class Vehicle(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    client = models.ForeignKey(Client, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    vin = models.CharField(max_length=17, blank=True)
    plate = models.CharField(max_length=30, blank=True)
    mileage = models.PositiveIntegerField(default=0)

class Room(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    capacity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    equipment = models.TextField(blank=True, max_length=1000)

class Project(models.Model):
    hours=models.DecimalField('Затрачено часов',max_digits=10,decimal_places=2,default=0,validators=[MinValueValidator(0)])
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    order = models.ForeignKey(WorkOrder, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    deadline = models.DateField(null=True, blank=True)
    stage = models.CharField(max_length=120, blank=True)

class ProjectTask(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='tasks')
    name = models.CharField(max_length=120)
    done = models.BooleanField(default=False)

class ClientPass(models.Model):
    visit_value = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    client = models.ForeignKey(Client, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    remaining = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    day = models.DateField(default=timezone.localdate)
    expiry = models.DateField(null=True, blank=True)
    frozen = models.BooleanField(default=False)

class PassAttendance(models.Model):
    token = models.CharField(max_length=64, unique=True, null=True, blank=True)
    subscription = models.ForeignKey(ClientPass, on_delete=models.CASCADE, related_name='attendance')
    day = models.DateTimeField(auto_now_add=True)

class RentalSession(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    room = models.ForeignKey(Room, on_delete=models.PROTECT)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, blank=True)
    rate = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    started = models.DateTimeField(default=timezone.now)
    ended = models.DateTimeField(null=True, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    @property
    def name(self): return self.room.name
    planned_end = models.DateTimeField(null=True, blank=True)
    tariff_snapshot = models.JSONField(default=dict, blank=True)

class PayrollAccrual(models.Model):
    rate = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    staff = models.ForeignKey(Staff, on_delete=models.PROTECT)
    month = models.DateField()
    kind = models.CharField(max_length=12, choices=[('fixed','Оклад'),('percent','Процент'),('piecework','Сдельная'),('timesheet','Табель'),('services','Процент от услуг сотрудника')])
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])
    paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    class Meta:
        unique_together = [('business','staff','month','kind')]

    @property
    def balance(self):
        return self.amount - self.paid

class PayrollPayment(models.Model):
    token = models.CharField(max_length=64, unique=True, null=True, blank=True)
    accrual = models.ForeignKey(PayrollAccrual, on_delete=models.CASCADE, related_name='payments')
    expense = models.OneToOneField(Expense, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    day = models.DateField(default=timezone.localdate)

class GroupSession(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    name = models.CharField('Название занятия', max_length=120)
    trainer = models.ForeignKey(Staff, on_delete=models.PROTECT, verbose_name='Тренер')
    room = models.ForeignKey(Room, on_delete=models.PROTECT, null=True, blank=True, verbose_name='Помещение')
    start = models.DateTimeField('Начало')
    end = models.DateTimeField('Окончание')
    capacity = models.PositiveIntegerField('Лимит участников', validators=[MinValueValidator(1)])
    price = models.DecimalField('Цена посещения, ₽', max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=12, default='planned', choices=[('planned','Запланировано'),('done','Завершено'),('cancelled','Отменено')])

class GroupParticipant(models.Model):
    session = models.ForeignKey(GroupSession, on_delete=models.CASCADE, related_name='participants')
    client = models.ForeignKey(Client, on_delete=models.PROTECT)
    subscription = models.ForeignKey(ClientPass, on_delete=models.PROTECT, null=True, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    status = models.CharField(max_length=12, default='planned', choices=[('planned','Записан'),('done','Посетил'),('cancelled','Не пришёл')])
    paid_at = models.DateTimeField(null=True, blank=True)
    attendance = models.OneToOneField(PassAttendance, on_delete=models.PROTECT, null=True, blank=True)
    class Meta:
        unique_together = [('session','client')]


class RepairOrder(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    staff = models.ForeignKey(Staff, on_delete=models.PROTECT, null=True, blank=True)
    post = models.ForeignKey(Room, on_delete=models.PROTECT, null=True, blank=True)
    title = models.CharField('Работы', max_length=160)
    labor = models.DecimalField('Стоимость работ', max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    day = models.DateField(default=timezone.localdate)
    deadline = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, max_length=2000)
    status = models.CharField(max_length=12, choices=[('new','Новый'),('work','В работе'),('done','Выполнен'),('cancelled','Отменён')], default='new')
    completed_on = models.DateField(null=True, blank=True)

    @property
    def total(self): return self.labor + sum((p.quantity*p.price for p in self.parts.all()), 0)
    @property
    def paid(self): return sum((p.amount for p in self.payments.all()), 0)
    @property
    def debt(self): return self.total-self.paid

class RepairPart(models.Model):
    order = models.ForeignKey(RepairOrder, on_delete=models.CASCADE, related_name='parts')
    product = models.ForeignKey(StockProduct, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)

class RepairPayment(models.Model):
    method = models.CharField(max_length=12, choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод'),('unknown','Не указан')], default='unknown')
    order = models.ForeignKey(RepairOrder, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])
    day = models.DateField(default=timezone.localdate)
    token = models.UUIDField(unique=True)


class LoyaltyAccount(models.Model):
    client = models.OneToOneField(Client, on_delete=models.PROTECT, related_name='loyalty_account')
    discount = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)

class GiftCertificate(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    client = models.ForeignKey(Client, on_delete=models.PROTECT)
    code = models.CharField(max_length=32, unique=True)
    nominal = models.DecimalField(max_digits=12, decimal_places=2)
    balance = models.DecimalField(max_digits=12, decimal_places=2)
    expires = models.DateField()
    day = models.DateField(default=timezone.localdate)

class LoyaltyOperation(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    client = models.ForeignKey(Client, on_delete=models.PROTECT)
    certificate = models.ForeignKey(GiftCertificate, on_delete=models.PROTECT, null=True, blank=True)
    kind = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=200)
    day = models.DateField(default=timezone.localdate)
    token = models.UUIDField(unique=True)


class FieldVisit(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, blank=True)
    staff = models.ForeignKey(Staff, on_delete=models.PROTECT, null=True, blank=True)
    name = models.CharField(max_length=120)
    address = models.CharField(max_length=300)
    start = models.DateTimeField()
    end = models.DateTimeField()
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    travel = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    cost = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    note = models.TextField(blank=True)
    status = models.CharField(max_length=12, default='planned', choices=[('planned','Запланирован'),('done','Выполнен'),('cancelled','Отменён')])
    completed_at = models.DateTimeField(null=True, blank=True)
    @property
    def total(self): return self.price + self.travel

class RentalTariff(models.Model):
    room = models.ForeignKey(Room, on_delete=models.CASCADE)
    weekday = models.PositiveSmallIntegerField(choices=[(0,'Понедельник'),(1,'Вторник'),(2,'Среда'),(3,'Четверг'),(4,'Пятница'),(5,'Суббота'),(6,'Воскресенье')])
    rate = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    class Meta:
        unique_together = [('room','weekday')]

class VisitRentalPayment(models.Model):
    method = models.CharField(max_length=12, choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод'),('unknown','Не указан')], default='unknown')
    visit = models.ForeignKey(FieldVisit, on_delete=models.PROTECT, null=True, blank=True, related_name='payments')
    rental = models.ForeignKey(RentalSession, on_delete=models.PROTECT, null=True, blank=True, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])
    day = models.DateField(default=timezone.localdate)
    token = models.UUIDField(unique=True)


class RetailReceipt(models.Model):
    bonus_rate = models.DecimalField(max_digits=5, decimal_places=2, default=1)
    rental = models.ForeignKey(RentalSession, null=True, blank=True, on_delete=models.PROTECT, related_name="retail_receipts")
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.PROTECT)
    day = models.DateField(default=timezone.localdate)
    token = models.CharField(max_length=36, unique=True)
    returned_on = models.DateField(null=True, blank=True)

    discount_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    bonus_used = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gift_used = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    bonus_earned = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gift = models.ForeignKey("GiftCertificate", null=True, blank=True, on_delete=models.PROTECT)

    @property
    def gross(self): return sum((line.total for line in self.lines.all()), 0)

    @property
    def total(self): return self.gross - self.discount_amount - self.bonus_used - self.gift_used

    @property
    def paid(self): return sum((p.amount for p in self.payments.all()), 0)

    @property
    def debt(self): return 0 if self.returned_on else self.total - self.paid

class RetailPayment(models.Model):
    receipt = models.ForeignKey(RetailReceipt, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    day = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=12, choices=[('cash','Наличные'),('card','Карта'),('transfer','Перевод'),('legacy','Не указан')])
    token = models.CharField(max_length=36, unique=True)


class ServiceMaterial(models.Model):
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name='materials')
    product = models.ForeignKey(StockProduct, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        unique_together = [('service', 'product')]

class BookingMaterial(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='material_usage')
    product = models.ForeignKey(StockProduct, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        unique_together = [('booking', 'product')]


class BookingPayment(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0.01)])
    day = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=12, choices=[("cash", "Наличные"), ("card", "Карта"), ("transfer", "Перевод")])
    token = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


# v0.32 — additive records; existing balances and historical prices remain intact.
PAYMENT_METHODS = [('cash','Наличные'),('card','Карта'),('transfer','Перевод'),('unknown','Не указан')]

class PassPayment(models.Model):
    subscription = models.ForeignKey(ClientPass, on_delete=models.PROTECT, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    day = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=12, choices=PAYMENT_METHODS, default='unknown')
    token = models.CharField(max_length=64, unique=True)

class RentalTimeTariff(models.Model):
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='time_tariffs')
    weekday = models.PositiveSmallIntegerField(choices=StaffSchedule.WEEKDAYS)
    start_time = models.TimeField()
    end_time = models.TimeField()
    rate = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(start_time__lt=models.F('end_time')), name='rental_band_positive_interval')]
        ordering = ['room_id','weekday','start_time']

class RentalReservation(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE)
    room = models.ForeignKey(Room, on_delete=models.PROTECT)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, blank=True)
    start = models.DateTimeField()
    end = models.DateTimeField()
    rate = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=12, default='planned', choices=[('planned','Забронировано'),('started','Начата'),('cancelled','Отменена')])
    session = models.OneToOneField(RentalSession, on_delete=models.PROTECT, null=True, blank=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(start__lt=models.F('end')), name='reservation_positive_interval')]
        ordering = ['start','pk']

class VisitMaterial(models.Model):
    visit = models.ForeignKey(FieldVisit, on_delete=models.CASCADE, related_name='materials')
    product = models.ForeignKey(StockProduct, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['visit','product'],name='visit_material_product_unique')]


# v0.33 — business-owned extensible CRM tables. IDs/field codes never change.
class CustomSection(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='custom_sections')
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    archived = models.BooleanField(default=False)
    template_key = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def nav_key(self): return f'custom_{self.pk}'

    def __str__(self): return self.name


class CustomStatus(models.Model):
    stage_key=models.CharField(max_length=40,blank=True,default='')
    section = models.ForeignKey(CustomSection, on_delete=models.CASCADE, related_name='statuses')
    name = models.CharField(max_length=60)
    position = models.PositiveSmallIntegerField(default=0)
    closed = models.BooleanField(default=False)
    archived = models.BooleanField(default=False)

    class Meta:
        ordering = ['position','pk']

    def __str__(self): return self.name


CUSTOM_FIELD_TYPES = [
    ('text','Короткий текст'),('long_text','Заметка'),('number','Число'),('money','Сумма, ₽'),
    ('date','Дата'),('datetime','Дата и время'),('boolean','Да / нет'),('choice','Список'),
    ('client','Клиент'),('staff','Сотрудник'),('product','Товар'),('order','Свободный заказ'),
    ('relation','Запись другого раздела'),('formula','Формула'),('file','Файл'),
]

class CustomField(models.Model):
    section = models.ForeignKey(CustomSection, on_delete=models.CASCADE, related_name='fields')
    code = models.SlugField(max_length=32)
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=16, choices=CUSTOM_FIELD_TYPES)
    required = models.BooleanField(default=False)
    visible = models.BooleanField(default=True)
    archived = models.BooleanField(default=False)
    position = models.PositiveSmallIntegerField(default=0)
    options = models.JSONField(default=list, blank=True)
    relation_section = models.ForeignKey(CustomSection, null=True, blank=True, on_delete=models.SET_NULL, related_name='incoming_fields')
    expression = models.CharField(max_length=180, blank=True)

    class Meta:
        ordering = ['position','pk']
        constraints = [models.UniqueConstraint(fields=['section','code'], name='custom_field_code_unique')]

    def __str__(self): return self.name


class CustomRecord(models.Model):
    section = models.ForeignKey(CustomSection, on_delete=models.CASCADE, related_name='records')
    title = models.CharField(max_length=160)
    status = models.ForeignKey(CustomStatus, null=True, blank=True, on_delete=models.SET_NULL)
    values = models.JSONField(default=dict, blank=True)
    due = models.DateField(null=True, blank=True)
    archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-pk']
        indexes = [models.Index(fields=['section','archived','status'],name='custom_rec_section_state')]

    def __str__(self): return self.title


class CustomAttachment(models.Model):
    record = models.ForeignKey(CustomRecord, on_delete=models.CASCADE, related_name='attachments')
    field = models.ForeignKey(CustomField, on_delete=models.CASCADE)
    filename = models.CharField(max_length=180)
    content = models.BinaryField()
    size = models.PositiveIntegerField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['record','field'],name='custom_attachment_unique')]


class CustomRule(models.Model):
    section = models.ForeignKey(CustomSection, on_delete=models.CASCADE, related_name='rules')
    name = models.CharField(max_length=80)
    event = models.CharField(max_length=12, choices=[('create','Создание записи'),('status','Переход в статус')])
    status = models.ForeignKey(CustomStatus, null=True, blank=True, on_delete=models.CASCADE)
    task_title = models.CharField(max_length=160)
    due_days = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)


class CustomTask(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='custom_tasks')
    record = models.ForeignKey(CustomRecord, on_delete=models.CASCADE, related_name='tasks', null=True, blank=True)
    rule = models.ForeignKey(CustomRule, on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=160)
    staff = models.ForeignKey(Staff, null=True, blank=True, on_delete=models.SET_NULL)
    due = models.DateField()
    done = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['done','due','pk']


class CustomAudit(models.Model):
    section = models.ForeignKey(CustomSection, on_delete=models.CASCADE, related_name='audit')
    record = models.ForeignKey(CustomRecord, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=24)
    detail = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-pk']


class Supplier(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='suppliers')
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    note = models.TextField(max_length=1000, blank=True)
    archived = models.BooleanField(default=False)

    def __str__(self): return self.name


class StockDocument(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='stock_documents')
    kind = models.CharField(max_length=16, choices=[('purchase','Закупка'),('production','Производство')])
    title = models.CharField(max_length=160)
    supplier = models.ForeignKey(Supplier,on_delete=models.PROTECT,null=True,blank=True)
    status = models.CharField(max_length=12, choices=[('draft','Черновик'),('posted','Проведён'),('cancelled','Отменён')], default='draft')
    created_at = models.DateTimeField(auto_now_add=True)
    posted_on = models.DateField(null=True, blank=True)
    total = models.DecimalField(max_digits=14,decimal_places=2,default=0)
    note = models.TextField(max_length=1000,blank=True)


class StockDocumentLine(models.Model):
    document = models.ForeignKey(StockDocument,on_delete=models.CASCADE,related_name='lines')
    product = models.ForeignKey(StockProduct,on_delete=models.PROTECT)
    direction = models.CharField(max_length=3, choices=[('in','Приход'),('out','Расход')])
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_cost = models.DecimalField(max_digits=10,decimal_places=2,default=0,validators=[MinValueValidator(0)])

    class Meta:
        constraints = [models.UniqueConstraint(fields=['document','product','direction'],name='stock_document_product_direction_unique')]


class StockDocumentPayment(models.Model):
    document = models.ForeignKey(StockDocument,on_delete=models.PROTECT,related_name='payments')
    amount = models.DecimalField(max_digits=14,decimal_places=2,validators=[MinValueValidator(0.01)])
    method = models.CharField(max_length=12,choices=PAYMENT_METHODS,default='unknown')
    day = models.DateField(default=timezone.localdate)
    token = models.UUIDField(unique=True)

class Outlet(models.Model):
    business=models.ForeignKey(Business,on_delete=models.CASCADE)
    name=models.CharField(max_length=100)
    address=models.CharField(max_length=200,blank=True)
    class Meta:
        unique_together=[('business','name')]
    def __str__(self): return self.name

class BinBalance(models.Model):
    outlet=models.ForeignKey(Outlet,on_delete=models.PROTECT)
    product=models.ForeignKey(StockProduct,on_delete=models.PROTECT)
    quantity=models.PositiveIntegerField(default=0)
    class Meta:
        unique_together=[('outlet','product')]

class Operation(models.Model):
    business=models.ForeignKey(Business,on_delete=models.CASCADE)
    record=models.ForeignKey(CustomRecord,null=True,on_delete=models.PROTECT)
    key=models.CharField(max_length=140)
    action=models.CharField(max_length=24)
    title=models.CharField(max_length=240)
    data=models.JSONField(default=dict)
    created=models.DateTimeField(auto_now_add=True)
    receipt=models.OneToOneField(RetailReceipt,null=True,on_delete=models.PROTECT)
    outlet=models.ForeignKey(Outlet,null=True,on_delete=models.PROTECT)
    order=models.OneToOneField(WorkOrder,null=True,on_delete=models.PROTECT)
    expense=models.OneToOneField(Expense,null=True,on_delete=models.PROTECT)
    class Meta:
        unique_together=[('business','key')]
        ordering=['-pk']

class Cycle(models.Model):
    record=models.OneToOneField(CustomRecord,on_delete=models.CASCADE)
    start=models.DateField()
    next_day=models.DateField()
    months=models.PositiveIntegerField()
    amount=models.DecimalField(max_digits=10,decimal_places=2)
    active=models.BooleanField(default=True)

class Workflow(models.Model):
    section=models.ForeignKey(CustomSection,on_delete=models.CASCADE)
    status=models.ForeignKey(CustomStatus,null=True,on_delete=models.PROTECT)
    field=models.ForeignKey(CustomField,null=True,on_delete=models.PROTECT)
    comparison=models.CharField(max_length=12)
    value=models.CharField(max_length=150)
    tasks=models.JSONField()
    active=models.BooleanField(default=True)
    order_amount=models.ForeignKey(CustomField,null=True,blank=True,on_delete=models.PROTECT,related_name='order_workflows')


class AIControlLog(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='control_log')
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created = models.DateTimeField(auto_now_add=True)
    summary = models.TextField()
    previous = models.JSONField(default=dict)
    revision = models.CharField(max_length=64)

    class Meta:
        ordering = ['-pk']

class WorkOrderPayment(models.Model):
    order = models.ForeignKey(WorkOrder,on_delete=models.CASCADE,related_name='order_payments')
    amount = models.DecimalField(max_digits=12,decimal_places=2)
    day = models.DateField(default=timezone.localdate)
    legacy = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['day','pk']
        indexes = [models.Index(fields=['day','order'])]
