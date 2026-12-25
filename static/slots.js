(() => {
    const picker = document.querySelector('#slot-picker');
    const day = document.querySelector('#slot-day');
    const start = document.querySelector('#id_start');
    const staff = document.querySelector('#id_staff');
    const service = document.querySelector('#id_service');
    const list = document.querySelector('#slot-list');
    const message = document.querySelector('#slot-message');
    let revision = 0;
    let staffRevision = 0;
    const submit = picker.closest('form').querySelector('button:not([type]), button[type="submit"]');
    async function refreshStaff() {
        const current = ++staffRevision;
        ++revision;
        const previous = staff.value;
        staff.replaceChildren(new Option('Выберите мастера', ''));
        staff.disabled = true;
        if (submit) submit.disabled = true;
        list.replaceChildren();
        if (!service.value) {
            message.textContent = 'Сначала выберите услугу.';
            return;
        }
        message.textContent = 'Загрузка мастеров…';
        try {
            const params = new URLSearchParams({staff_only: '1', service: service.value});
            const response = await fetch(`${picker.dataset.url}?${params}`, {cache: 'no-store'});
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (current !== staffRevision) return;
            for (const item of data.staff) staff.add(new Option(item.name, String(item.id)));
            staff.value = data.staff.some(item => String(item.id) === previous) ? previous : '';
            staff.disabled = !data.staff.length;
            if (submit) submit.disabled = !data.staff.length;
            if (!data.staff.length) {
                message.textContent = 'Нет доступных специалистов для этой услуги.';
                return;
            }
            refresh();
        } catch {
            if (current === staffRevision) message.textContent = 'Не удалось загрузить мастеров. Выберите услугу повторно.';
        }
    }
    day.value = start.value.slice(0, 10) || new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Moscow'}).format(new Date());
    async function refresh() {
        const current = ++revision;
        list.replaceChildren();
        if (!day.value || !staff.value || !service.value) {
            message.textContent = 'Выберите услугу, сотрудника и дату.';
            return;
        }
        message.textContent = 'Загрузка…';
        const params = new URLSearchParams({day: day.value, staff: staff.value, service: service.value, booking: picker.dataset.booking});
        try {
            const response = await fetch(`${picker.dataset.url}?${params}`, {cache: 'no-store'});
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (current !== revision) return;
            message.textContent = data.message || (data.slots.length ? 'Свободное время (МСК)' : 'Нет свободных окон. Проверьте рабочий график.');
            for (const time of data.slots) {
                const button = document.createElement('button');
                button.type = 'button';
                button.textContent = time;
                button.style.padding = '10px 4px';
                button.style.background = 'var(--crm-soft)';
                button.style.color = 'var(--crm-link,var(--accent))';
                button.addEventListener('click', () => {
                    start.value = `${day.value}T${time}`;
                    for (const item of list.children) {
                        item.style.background = 'var(--crm-soft)';
                        item.style.color = 'var(--crm-link,var(--accent))';
                    }
                    button.style.background = 'var(--accent)';
                    button.style.color = 'var(--crm-on,#fff)';
                });
                list.append(button);
            }
        } catch {
            if (current === revision) message.textContent = 'Не удалось загрузить время. Попробуйте снова.';
        }
    }
    service.addEventListener('change', refreshStaff);
    for (const field of [day, staff]) field.addEventListener('change', refresh);
    start.addEventListener('change', () => { day.value = start.value.slice(0, 10); refresh(); });
    refreshStaff();
})();
