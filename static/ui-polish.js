(() => {
    const toast = document.createElement('div');
    toast.className = 'slotix-toast';
    toast.setAttribute('role', 'status');
    toast.hidden = true;
    document.body.append(toast);
    let timer;
    function notify(message) {
        clearTimeout(timer);
        toast.textContent = message;
        toast.hidden = false;
        timer = setTimeout(() => { toast.hidden = true; }, 3500);
    }
    const copy = document.getElementById('copy-public-link');
    if (copy) {
        new MutationObserver(() => {
            if (copy.textContent.trim() === 'Ссылка скопирована') notify('Ссылка скопирована');
            else if (copy.textContent.includes('Скопируйте выделенную')) notify('Скопируйте выделенную ссылку вручную');
        }).observe(copy, { childList: true, characterData: true, subtree: true });
    }
    document.addEventListener('submit', event => {
        const button = event.submitter;
        if (!button || event.defaultPrevented || event.target.method.toLowerCase() !== 'post') return;
        button.classList.add('slotix-pending');
        setTimeout(() => button.classList.remove('slotix-pending'), 8000);
    });
    window.addEventListener('pageshow', () => {
        document.querySelectorAll('.slotix-pending').forEach(button => button.classList.remove('slotix-pending'));
    });
    if (document.querySelector('.errorlist:not(:empty)')) notify('Проверьте выделенные поля формы');
})();
