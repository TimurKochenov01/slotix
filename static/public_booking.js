const form = document.getElementById('public-form');
const service = form.elements.service;
const staff = form.elements.staff;
const day = form.elements.day;
const slot = form.elements.slot;
function refreshSelection() {
    const params = new URLSearchParams({service: service.value, staff: staff.value, day: day.value});
    window.location.search = params.toString();
}
service.addEventListener('change', () => { staff.value = ''; refreshSelection(); });
staff.addEventListener('change', refreshSelection);
day.addEventListener('change', refreshSelection);
form.querySelector('button').disabled = !slot.options.length;
