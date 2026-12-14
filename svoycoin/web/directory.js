const pages = {
  roles: ['Роли', 'Управляй именами, цветами и отображением ролей.', 'Создать роль'],
  channels: ['Каналы', 'Категории, текстовые и голосовые каналы, форумы и активные ветки.', 'Создать канал'],
  members: ['Участники', 'Найди человека по имени, никнейму или Discord ID.'],
};
const channelTypes = {
  0: 'Текстовый', 2: 'Голосовой', 4: 'Категория', 5: 'Объявления',
  10: 'Ветка объявлений', 11: 'Публичная ветка', 12: 'Приватная ветка',
  13: 'Сцена', 15: 'Форум', 16: 'Медиа',
};
const thread = type => [10, 11, 12].includes(type);
const textChannel = type => [0, 5, 15, 16].includes(type);
const slowMode = type => [0, 2, 13, 15, 16].includes(type) || thread(type);
const el = id => document.getElementById(id);
function node(tag, label, cls) {
  const item = document.createElement(tag);
  if (label) item.textContent = label;
  if (cls) item.className = cls;
  return item;
}

export function createDirectory(api) {
  const state = { guild: null, section: '', items: [], data: null, serial: 0 };
  const editor = el('directory-editor');
  const search = el('directory-search');
  const path = () => `/api/directory/${state.guild.id}/${state.section}`;
  function issue(id, text = '') {
    el(id).hidden = !text;
    el(id).textContent = text;
  }
  function stop() {
    state.serial++;
    if (editor.open) editor.close();
    el('directory').hidden = true;
    document.querySelectorAll('[data-directory]').forEach(button => button.removeAttribute('aria-current'));
  }
  function open(guild, section) {
    Object.assign(state, { guild, section, items: [], data: null, target: null });
    el('directory').hidden = false;
    el('directory-server').textContent = guild.name;
    const [title, description, create] = pages[section];
    el('directory-title').textContent = title;
    el('directory-crumb').textContent = title;
    el('directory-description').textContent = description;
    el('directory-create').textContent = create || '';
    el('directory-create').hidden = true;
    search.value = '';
    document.querySelectorAll('[data-directory]').forEach(button =>
      button.setAttribute('aria-current', String(button.dataset.directory === section)));
    void load();
  }
  async function load({ more = false, focus, quiet = false } = {}) {
    const serial = ++state.serial;
    const params = new URLSearchParams();
    if (search.value.trim()) params.set('q', search.value.trim());
    if (more && state.data?.next) params.set('after', state.data.next);
    if (!more && !quiet) el('directory-rows').replaceChildren();
    if (!quiet) el('directory-count').textContent = 'Загрузка…';
    issue('directory-error');
    el('directory-more').disabled = true;
    try {
      const data = await api(`${path()}?${params}`);
      if (serial !== state.serial) return;
      state.data = data;
      state.items = more ? [...state.items, ...data.items] : data.items;
      render();
      if (focus) document.getElementById('row-' + focus)?.focus();
    } catch (error) {
      if (serial !== state.serial) return;
      issue('directory-error', error.message);
      el('directory-count').textContent = '';
      el('directory-more').hidden = true;
    } finally {
      if (serial === state.serial) el('directory-more').disabled = false;
    }
  }

  function render() {
    const roles = new Map((state.data.roles || []).map(role => [role.id, role.name]));
    const more = el('directory-more');
    el('directory-create').hidden = !state.data.can_create;
    more.hidden = !state.data.next;
    el('directory-count').textContent = `${state.data.next ? 'Загружено' : 'В списке'} · ${state.items.length}`;
    const rows = state.items.map(item => {
      const row = node('button', null, 'directory-row');
      row.type = 'button';
      row.id = 'row-' + item.id;
      const symbol = node('span', null, 'directory-icon');
      symbol.setAttribute('aria-hidden', 'true');
      if (state.section === 'roles') {
        const color = node('span', null, 'role-dot');
        color.style.backgroundColor = '#' + (item.color || 0x829e8c).toString(16).padStart(6, '0');
        symbol.append(color);
      } else if (state.section === 'channels') {
        symbol.textContent = item.type === 4 ? '▤' : [2, 13].includes(item.type) ? '◖' : '#';
      } else if (item.avatar && /^[\w]+$/.test(item.avatar)) {
        const image = node('img');
        image.src = `https://cdn.discordapp.com/avatars/${item.id}/${item.avatar}.png?size=64`;
        image.loading = 'lazy';
        image.alt = '';
        symbol.append(image);
      } else {
        symbol.textContent = item.name.slice(0, 1).toUpperCase();
      }
      const copy = node('span', null, 'directory-copy');
      const detail = state.section === 'roles' ? (item.everyone ? 'Роль сервера' : item.managed ? 'Управляется Discord' : `Позиция ${item.position}`)
        : state.section === 'channels' ? [channelTypes[item.type] || 'Канал Discord', item.parent_name].filter(Boolean).join(' · ')
        : ['@' + item.username, item.bot ? 'Бот' : '', ...item.roles.map(id => roles.get(id)).filter(Boolean)].filter(Boolean).join(' · ');
      copy.append(node('b', item.name), node('small', detail));
      const editable = item.editable || item.can_nick || item.can_roles;
      row.append(symbol, copy, node('span', editable ? 'Настроить ›' : 'Открыть ›', 'directory-row-action'));
      row.addEventListener('click', () => showEditor(item));
      return row;
    });
    el('directory-rows').replaceChildren(...(rows.length ? rows : [node('p', 'Ничего не найдено.', 'directory-empty')]));
  }

  function field(key, label, value, options = {}) {
    const wrap = node('div', null, 'editor-field');
    const name = node('label', label);
    const input = options.choices ? node('select') : node(options.multiline ? 'textarea' : 'input');
    input.id = name.htmlFor = 'editor-' + key;
    input.name = key;
    if (options.choices) for (const [id, text] of options.choices) input.append(new Option(text, id));
    else if (!options.multiline) input.type = options.type || 'text';
    if (options.limit) input.maxLength = options.limit;
    if (options.max !== undefined) { input.min = 0; input.max = options.max; }
    if (options.type === 'checkbox') input.checked = !!value;
    else input.value = value ?? '';
    input.disabled = !!options.disabled;
    input.required = !!options.required;
    wrap.append(name, input);
    el('editor-fields').append(wrap);
    return input;
  }

  function showEditor(item, options = {}) {
    const currentPage = state.section;
    state.target = item;
    state.editPath = path() + '/' + (item?.id || 'new');
    el('editor-title').textContent = item?.name || pages[currentPage][2];
    el('editor-subtitle').textContent = item ? 'ID Discord · ' + item.id : state.guild.name;
    issue('editor-error');
    el('editor-fields').replaceChildren();
    el('editor-roles').replaceChildren();
    el('editor-roles').hidden = true;
    const editable = item ? (item.editable || item.can_nick || item.can_roles) : state.data.can_create;
    if (!editable) issue('editor-error', 'Редактирование недоступно из-за прав или иерархии Discord.');
    el('editor-save').hidden = !editable || (currentPage === 'members' && !item.can_nick);
    if (currentPage === 'roles') {
      field('name', 'Название', item?.name, { limit: 100, required: true, disabled: !editable });
      field('color', 'Цвет', '#' + (item?.color || 0).toString(16).padStart(6, '0'), { type: 'color', disabled: !editable });
      field('hoist', 'Показывать отдельно в списке', item?.hoist, { type: 'checkbox', disabled: !editable });
      field('mentionable', 'Разрешить упоминания роли', item?.mentionable, { type: 'checkbox', disabled: !editable });
    } else if (currentPage === 'channels') {
      const type = item?.type ?? Number(options.type ?? 0);
      if (!item) {
        const select = field('type', 'Тип канала', String(type), { choices: [[0, 'Текстовый'], [2, 'Голосовой'], [4, 'Категория']] });
        select.addEventListener('change', () => showEditor(null, { type: select.value, name: el('editor-name').value }));
      }
      field('name', 'Название', item?.name ?? options.name, { limit: 100, required: true, disabled: !editable });
      if (type !== 4 && !thread(type)) field('parent_id', 'Категория', item?.parent_id || '', {
        choices: [['', 'Без категории'], ...state.data.categories.map(category => [category.id, category.name])],
        disabled: !editable,
      });
      if (textChannel(type)) field('topic', 'Тема', item?.topic, { multiline: true, limit: [15, 16].includes(type) ? 4096 : 1024, disabled: !editable });
      if (slowMode(type)) field('rate_limit_per_user', 'Медленный режим, сек.', item?.rate_limit_per_user || 0, {
        type: 'number', max: 21600, disabled: !editable,
      });
      if ([2, 13].includes(type)) field('user_limit', 'Лимит участников (0 без лимита)', item?.user_limit || 0, {
        type: 'number', max: type === 13 ? 10000 : 99, disabled: !editable,
      });
    } else {
      field('nick', 'Никнейм на сервере', item.nick, { limit: 32, disabled: !item.can_nick });
      drawRoles(item);
    }
    state.original = values();
    if (!editor.open) editor.showModal();
  }

  function drawRoles(member) {
    const container = el('editor-roles');
    const existing = new Set(member.roles);
    const filter = node('input');
    filter.type = 'search';
    filter.setAttribute('aria-label', 'Поиск роли');
    filter.placeholder = 'Найти роль';
    const list = node('div', null, 'editor-role-list');
    const renderRoles = () => {
      const query = filter.value.trim().toLowerCase();
      const items = state.data.roles.filter(role => !role.everyone && (!query || role.name.toLowerCase().includes(query)));
      list.replaceChildren(...items.map(role => {
        const line = node('label', null, 'editor-role');
        line.append(node('span', role.name));
        const active = existing.has(role.id);
        const box = node('input');
        box.type = 'checkbox';
        box.checked = active;
        box.disabled = !role.editable || !member.can_roles;
        box.addEventListener('change', async () => {
          box.disabled = true;
          issue('editor-error');
          const target = state.editPath;
          const checked = box.checked;
          try {
            await write(target, { role: role.id, assigned: checked });
            if (checked) existing.add(role.id);
            else existing.delete(role.id);
            member.roles = [...existing];
            void load({ quiet: true });
          } catch (error) {
            box.checked = !checked;
            if (target === state.editPath) issue('editor-error', error.message);
          } finally {
            box.disabled = false;
          }
        });
        line.append(box);
        return line;
      }));
    };
    filter.addEventListener('input', renderRoles);
    renderRoles();
    container.replaceChildren(node('h3', 'Роли участника'), filter, list);
    container.hidden = false;
  }

  function values() {
    const data = {};
    for (const input of el('editor-fields').querySelectorAll('input,select,textarea')) {
      if (input.disabled) continue;
      const { name, type, value } = input;
      if (type === 'checkbox') data[name] = input.checked;
      else if (type === 'number' || name === 'type') data[name] = Number(value);
      else if (type === 'color') data[name] = Number.parseInt(value.slice(1), 16);
      else if (name === 'parent_id' || name === 'nick') data[name] = value || null;
      else data[name] = value;
    }
    return data;
  }
  function write(url, data) {
    return api(url, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
  }
  el('directory-form').addEventListener('submit', async event => {
    event.preventDefault();
    const button = el('editor-save');
    if (button.disabled || button.hidden) return;
    const desired = values();
    const changes = state.target ? Object.fromEntries(
      Object.entries(desired).filter(([key, value]) => value !== state.original[key])
    ) : desired;
    if (!Object.keys(changes).length) { editor.close(); return; }
    button.disabled = true;
    issue('editor-error');
    try {
      await write(state.editPath, changes);
      editor.close();
      await load({ focus: state.target?.id });
    } catch (error) {
      issue('editor-error', error.message);
    } finally {
      button.disabled = false;
    }
  });
  el('directory-create').addEventListener('click', () => showEditor(null));
  el('editor-cancel').addEventListener('click', () => editor.close());
  el('editor-close').addEventListener('click', () => editor.close());
  el('directory-more').addEventListener('click', () => void load({ more: true }));
  let searchTimer;
  search.addEventListener('input', () => {
    clearTimeout(searchTimer);
    state.serial++;
    searchTimer = setTimeout(() => {
      if (!el('directory').hidden) void load();
    }, 250);
  });
  return { open, stop };
}
