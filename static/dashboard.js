(() => {
    const panels = [...document.querySelectorAll('[data-panel]')];
    const links = [...document.querySelectorAll('[data-nav]')];

    function show() {
        let key = location.hash.slice(1) || 'home';
        if (!panels.some(p => p.dataset.panel === key)) key = 'home';
        panels.forEach(p => p.hidden = p.dataset.panel !== key);
        links.forEach(a => {
            if (a.dataset.nav === key) a.setAttribute('aria-current', 'page');
            else a.removeAttribute('aria-current');
        });
        window.scrollTo(0, 0);
    }

    window.addEventListener('hashchange', show);
    show();
    window.Telegram?.WebApp?.ready();
    window.Telegram?.WebApp?.expand();
})();
