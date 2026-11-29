(() => {
  const normalize = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const results = document.querySelector('[data-search]');
  if (results) {
    const term = new URLSearchParams(location.search).get('s')?.trim() ?? '';
    const input = document.querySelector('.search-field');
    if (input) input.value = term;
    if (!term) results.textContent = 'Escribe un titular, tema o categoría en el buscador.';
    else fetch(results.dataset.search).then(response => {
      if (!response.ok) throw Error('Índice no disponible');
      return response.json();
    }).then(rows => {
      const matches = rows.filter(row => normalize(`${row.title} ${row.excerpt} ${row.category}`).includes(normalize(term)));
      const list = document.createElement('ol');
      for (const row of matches.slice(0, 100)) {
        if (!/^20\d{2}\/\d{2}\/\d{2}\/[\w-]+\/$/.test(row.path)) continue;
        const item = document.createElement('li');
        const link = document.createElement('a');
        link.href = `../${row.path}`;
        link.textContent = row.title;
        item.append(link, ` · ${row.date}`);
        list.append(item);
      }
      results.textContent = matches.length ? `${matches.length} resultados en la edición espejo` : 'No encontramos coincidencias.';
      if (matches.length) results.append(list);
    }).catch(() => { results.textContent = 'El índice de búsqueda no está disponible.'; });
  }

  const weather = document.querySelector('[data-weather]');
  if (weather) {
    const status = weather.querySelector('[role=status]');
    const select = weather.querySelector('select');
    const days = weather.querySelector('[data-weather-days]');
    fetch(weather.dataset.weather).then(response => {
      if (!response.ok) throw Error('Pronóstico no disponible');
      return response.json();
    }).then(cities => {
      const entries = Object.entries(cities);
      if (!entries.length) throw Error('Falta una copia del pronóstico');
      for (const [key, city] of entries) select.add(new Option(city.name, key));
      select.value = cities.santiago ? 'santiago' : entries[0][0];
      const update = () => {
        const city = cities[select.value];
        const updated = new Date(city.observed);
        const age = Date.now() - updated.getTime();
        const time = new Intl.DateTimeFormat('es-CL', {dateStyle:'short',timeStyle:'short',timeZone:city.timezone}).format(updated);
        status.textContent = age > 6 * 60 * 60 * 1000
          ? `Último pronóstico guardado ${time}. No hay datos actuales.`
          : `${city.icon} ${city.temp} °C · ${city.summary} · Actualizado ${time}`;
        days.replaceChildren();
        if (age <= 6 * 60 * 60 * 1000) for (const day of city.days) {
          const value = document.createElement('span');
          value.textContent = `${day.date.slice(5)} · ${day.max}° / ${day.min}°`;
          days.append(value);
        }
      };
      select.addEventListener('change', update);
      update();
    }).catch(() => {
      select.disabled = true;
      status.textContent = 'Pronóstico temporalmente no disponible.';
    });
  }
})();
