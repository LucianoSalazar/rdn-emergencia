(function () {
  'use strict';
  const toggle = document.querySelector('.nav-toggle');
  const nav = document.querySelector('#primary-nav');
  if (toggle && nav) toggle.addEventListener('click', () => {
    const open = toggle.getAttribute('aria-expanded') === 'true';
    toggle.setAttribute('aria-expanded', String(!open));
    nav.classList.toggle('is-open', !open);
  });
  const searchToggle = document.querySelector('.search-toggle');
  const search = document.querySelector('#header-search');
  if (searchToggle && search) searchToggle.addEventListener('click', () => {
    const open = searchToggle.getAttribute('aria-expanded') === 'true';
    searchToggle.setAttribute('aria-expanded', String(!open));
    search.hidden = open;
    if (!open) search.querySelector('input[type="search"]')?.focus();
  });
  document.querySelectorAll('[data-rdn-copy]').forEach((button) => {
    button.addEventListener('click', async () => {
      const url = button.getAttribute('data-rdn-copy');
      if (!url) return;
      try {
        await navigator.clipboard.writeText(url);
        button.textContent = 'Enlace copiado';
      } catch (_) {
        const field = document.createElement('textarea');
        field.value = url;
        field.setAttribute('readonly', '');
        field.style.position = 'fixed';
        field.style.opacity = '0';
        document.body.appendChild(field);
        field.select();
        document.execCommand('copy');
        field.remove();
        button.textContent = 'Enlace copiado';
      }
      window.setTimeout(() => { button.textContent = 'Copiar enlace'; }, 1800);
    });
  });
})();

