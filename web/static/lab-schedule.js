(() => {
  const $ = id => document.getElementById('ls-' + id);
  const items = JSON.parse($('data').textContent);
  const own = $('data').dataset.me;
  const person = name => name === own ? 'Вы' : name;
  const days = [...$('grid').querySelectorAll('[data-date]')];
  const types = [...document.querySelectorAll('.ls-kind input')];
  const labels = Object.fromEntries(types.map(c => [c.value, c.parentElement.textContent]));
  const node = (tag, text, cls = '') => {
    const n = document.createElement(tag);
    n.className = cls;
    n.textContent = text;
    return n;
  };
  const editor = $('editor');
  const dateFmt = new Intl.DateTimeFormat('ru-RU', {weekday:'short', day:'numeric', month:'long'});
  let active = (days.find(d => d.dataset.date === location.hash.slice(1)) ||
                days.find(d => d.classList.contains('ls-today')) ||
                days.find(d => items.some(i => i.start === d.dataset.date)) || days[0]).dataset.date;
  const short = i => i.kind === 'shift' ? person(i.person) : [i.key, i.title].filter(Boolean).join(' ');
  function edit(i) {
    editor.reset();
    const f = editor.elements;
    f.project.disabled = !!i;
    f.shift.value = i?.shift || '';
    f.person.value = i?.person || $('person').value;
    f.day.value = i?.start || active;
    if (i) {
      f.project.value = i.pid;
      [f.start.value, f.end.value] = i.hours.split('–');
    }
    $('title').textContent = i ? 'Изменить смену' : 'Новая смена';
    $('delete').hidden = !i;
    f.end.setCustomValidity('');
    $('dialog').showModal();
  }
  if (editor) {
    $('new').onclick = () => edit();
    $('close').onclick = () => $('dialog').close();
    editor.oninput = () => {
      const f = editor.elements;
      f.end.setCustomValidity(f.start.value >= f.end.value ? 'Окончание должно быть позже начала смены.' : '');
    };
    editor.onsubmit = e => {
      if (e.submitter === $('delete') && !confirm('Удалить смену?')) return e.preventDefault();
      editor.elements.project.disabled = false;
    };
  }
  function agenda(events) {
    $('date').textContent = dateFmt.format(new Date(active + 'T12:00:00'));
    const container = $('events');
    container.replaceChildren();
    for (const i of events) {
      const card = node('div', '', 'ls-entry');
      card.dataset.kind = i.kind;
      const title = node(i.url ? 'a' : 'strong', short(i));
      if (i.url) title.href = i.url;
      card.append(node('small', [labels[i.kind],i.hours].filter(Boolean).join(' · ')),title);
      const detail = [i.project, i.kind !== 'shift' && person(i.person), i.instrument, i.status].filter(Boolean);
      if (i.start !== i.end) detail.push([i.start,i.end].map(d => d.slice(5).split('-').reverse().join('.')).join(' – '));
      card.append(node('p', detail.join(' · ')));
      if (i.shift && editor && [...editor.elements.project.options].some(o => o.value === i.pid)) {
        const button = node('button','Изменить');
        button.onclick = () => edit(i);
        card.append(button);
      }
      container.append(card);
    }
    if (!events.length) container.append(node('p','На этот день событий нет.', 'ls-empty'));
  }
  function usage(filtered) {
    const group = new Map();
    for (const i of filtered) {
      if (!i.device || i.kind === 'task') continue;
      if (!group.has(i.device)) group.set(i.device, {name:i.title, run:0, repair:0, booking:0, link:i.url});
      group.get(i.device)[i.kind] += i.kind === 'booking' ? 1 : i.seconds;
    }
    const hours = s => (s/3600).toLocaleString('ru-RU',{maximumFractionDigits:2}) + ' ч';
    $('usage').replaceChildren();
    for (const g of [...group.values()].sort((a,b) => b.run - a.run)) {
      const row = node('a','','ls-resource');
      row.href = g.link;
      row.append(node('strong',g.name),node('span','Сеансы · ' + hours(g.run)),
                 node('span','Ремонт · ' + hours(g.repair)),node('span','Брони · ' + g.booking));
      $('usage').append(row);
    }
    if (!group.size) $('usage').append(node('p','Нет событий приборов.', 'ls-empty'));
  }
  function render() {
    const enabled = new Set(types.filter(c => c.checked).map(c => c.value));
    const query = $('search').value.toLowerCase().trim();
    const filtered = items.filter(i => enabled.has(i.kind) &&
      (!$('person').value || $('person').value === i.person) &&
      (!$('device').value || $('device').value === i.device) &&
      (!query || [i.title,i.project,i.key,person(i.person),i.instrument,i.status].join(' ').toLowerCase().includes(query)));
    for (const d of days) {
      const day = d.dataset.date;
      const events = filtered.filter(i => i.start <= day && i.end >= day);
      const content = d.querySelector('span');
      content.replaceChildren();
      // Show a mix of event types instead of burying a shift under many tasks.
      const firstByKind = [];
      const seen = new Set();
      for (const i of events) {
        if (!seen.has(i.kind)) firstByKind.push(i);
        seen.add(i.kind);
      }
      const previews = firstByKind.slice(0,3);
      for (const item of events) {
        if (previews.length >= 3) break;
        if (!previews.includes(item)) previews.push(item);
      }
      for (const i of previews) {
        const chip = node('span',short(i),'ls-event');
        chip.dataset.kind = i.kind;
        chip.title = short(i);
        content.append(chip);
      }
      if (events.length > 3) content.append(node('small','+' + (events.length - 3)));
      d.setAttribute('aria-pressed',String(day === active));
      d.setAttribute('aria-label',day + ', событий ' + events.length);
      if (day === active) agenda(events);
    }
    usage(filtered);
  }
  days.forEach(d => d.onclick = () => {
    active = d.dataset.date;
    history.replaceState(null,'','#' + active);
    render();
  });
  [...types,$('person'),$('device'),$('search')].forEach(field => field.oninput = render);
  $('reset').onclick = () => {
    types.forEach(c => c.checked = true);
    $('person').value = $('device').value = $('search').value = '';
    render();
  };
  render();
})();
