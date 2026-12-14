import { createDirectory } from './directory.js';

const bots = {
  economy: {
    name: 'Экономика', caption: 'Баланс и игры', type: 'СВОИ · ЭКОНОМИКА',
    description: 'Управляй валютой сервера, наградами и параметрами игр.',
    summary: 'Изменения применяются к выбранному серверу.',
    groups: [
      ['Баланс и награды', 'Сколько очков получают участники.', [
        ['start_balance', 'Стартовый баланс', 'Для новых кошельков', 0, 1e12],
        ['daily_reward', 'Ежедневная награда', 'В очках', 1, 1e12],
        ['daily_interval', 'Пауза между наградами', 'В часах', 1, 31536000, 3600],
      ]],
      ['Игры и ставки', 'Лимиты для новых ставок и партий.', [
        ['min_bet', 'Минимальная ставка', 'В очках', 1, 1e12],
        ['max_bet', 'Максимальная ставка', 'В очках', 1, 1e12],
        ['mines', 'Мины на поле', 'От 1 до 15', 1, 15],
        ['spin_seconds', 'Вращение рулетки', 'В секундах · 0 отключает анимацию', 0, 10],
      ]],
      ['Розыгрыши', 'Частота обновления таймера и числа участников.', [
        ['giveaway_refresh', 'Обновлять карточку каждые', 'В секундах · от 1 до 60', 1, 60],
      ]],
      ['Тайм-ауты', 'Сроки для новых действий.', [
        ['game_timeout', 'Ход в игре', 'В секундах', 1, 31536000],
        ['screen_timeout', 'Экран и черновик ставки', 'В секундах', 1, 31536000],
        ['proposal_timeout', 'Предложение пары', 'В секундах', 1, 31536000],
      ]],
    ],
  },
  applications: {
    name: 'Антикраш', caption: 'Защита и автоматизация', type: 'СВОИ · АНТИКРАШ',
    description: 'Управляй заявками, ролями, голосовыми комнатами и журналом.',
    summary: 'Бот получает изменения с панели автоматически.',
    groups: [
      ['Приём заявок', 'Автоматическое одобрение запросов на вступление.', [
        ['approve', 'Автопринятие заявок', 'Одобрять новые заявки', 'boolean'],
        ['interval', 'Проверять каждые', 'В секундах', 1000, 60000, 1000],
      ]],
      ['Роли', 'Доступные боту роли этого сервера.', [
        ['join_role', 'Роль при вступлении', 'Для новых участников', 'roles'],
        ['tag_role', 'Роль за тег сервера', 'Для участников с тегом СВОИ', 'roles'],
      ]],
      ['Голосовые и журнал', 'Управление автоматизацией сервера.', [
        ['voice_lobby', 'Канал для создания комнат', 'Голосовой канал', 'channels'],
        ['voice_banner', 'Счётчик в баннере', 'Показывать число людей в войсе', 'boolean'],
        ['publish_logs', 'Журнал в Discord', 'Использует канал, настроенный в /anticrash', 'boolean'],
      ]],
    ],
  },
};

const el = id => document.getElementById(id);
const state = { servers: [], guild: null, bot: null, data: null, inputs: [], patch: {}, loading: 0 };
const api = async (path, options) => {
  const request = await fetch(path, options);
  if (!request.ok) throw Object.assign(new Error(await request.text()), { status: request.status });
  return request.json();
};
const directory = createDirectory(api);
const settingsPath = () => `/api/settings/${state.guild.id}/${state.bot}`;
const node = (name, text, cls) => {
  const n = document.createElement(name);
  if (text) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
function notice(message = '') {
  el('notice').hidden = !message;
  el('notice').textContent = message;
}
function status() {
  const dirty = Object.keys(state.patch).length > 0;
  el('save').disabled = !dirty || state.saving;
  el('discard').disabled = !dirty || state.saving;
  el('reset').disabled = state.saving;
  el('save-state').parentElement.classList.toggle('dirty', dirty);
  el('save-state').textContent = state.saving ? 'Сохраняем изменения…' : dirty ? 'Есть несохранённые изменения'
    : state.data.applied < state.data.revision ? 'Ждём подтверждения от бота' : 'Настройки применены';
}
function history() {
  const lines = state.data.history.map(row => node('p', `Версия ${row.revision} · ${new Intl.DateTimeFormat('ru', {
    dateStyle: 'medium', timeStyle: 'short',
  }).format(new Date(row.created * 1000))}${row.archived ? ' · Сохранена в GitHub' : state.archive ? ' · Ожидает копирования в GitHub' : ''}`));
  el('history').replaceChildren(...(lines.length ? lines : [node('p', 'Изменений пока нет.')]));
}
function drawForm() {
  state.inputs = [];
  state.patch = {};
  const groups = bots[state.bot].groups.map(([title, description, fields]) => {
    const group = node('section', '', 'group');
    group.append(node('h3', title), node('p', description));
    for (const [key, label, caption, kind, max, scale = 1] of fields) {
      const row = node('div', '', 'field');
      const heading = node('div');
      const fieldLabel = node('label', label);
      fieldLabel.htmlFor = 'field-' + key;
      heading.append(fieldLabel, node('small', caption));
      const input = node(typeof kind === 'string' && kind !== 'boolean' ? 'select' : 'input');
      input.id = fieldLabel.htmlFor;
      if (kind === 'boolean') {
        input.type = 'checkbox';
      } else if (typeof kind === 'number') {
        input.type = 'number';
        input.required = true;
        input.step = 'any';
        input.min = String(kind / scale);
        input.max = String(Math.max(max, state.data.values[key]) / scale);
      } else {
        const choices = [...state.data[kind]].sort((a, b) => a.name.localeCompare(b.name, 'ru'));
        input.append(new Option('Отключено', ''));
        for (const option of choices) input.append(new Option(option.name, option.id));
        const active = state.data.values[key];
        if (active && !choices.some(option => option.id === active)) {
          input.append(new Option('Текущий выбор недоступен', active));
        }
      }
      const show = value => {
        if (kind === 'boolean') input.checked = value;
        else input.value = typeof kind === 'number' ? String(value / scale) : value;
      };
      show(state.data.values[key]);
      input.addEventListener('input', () => {
        const numeric = Math.round(input.valueAsNumber * scale);
        const value = kind === 'boolean' ? input.checked : typeof kind === 'number' ? numeric : input.value;
        if (value === state.data.values[key]) delete state.patch[key];
        else state.patch[key] = value;
        notice();
        status();
      });
      state.inputs.push({ key, show, input });
      row.append(heading, input);
      group.append(row);
    }
    return group;
  });
  el('fields').replaceChildren(...groups);
  el('form').hidden = false;
  status();
  history();
}
function updateConnection(online) {
  const connection = el('connection');
  connection.classList.toggle('off', !online);
  connection.querySelector('span').textContent = online ? 'Подключён' : 'Нет связи с ботом';
}
function nav() {
  const icon = el('server-icon');
  icon.textContent = state.guild.name.slice(0, 2).toUpperCase();
  if (state.guild.icon) {
    const img = node('img');
    img.src = `https://cdn.discordapp.com/icons/${state.guild.id}/${state.guild.icon}.png?size=64`;
    img.alt = '';
    icon.replaceChildren(img);
  }
  el('server').value = state.guild.id;
  el('directory-nav').hidden = !state.guild.directory;
  el('bots').replaceChildren(...Object.keys(bots).filter(bot => state.guild.bots[bot]).map(bot => {
    const info = bots[bot];
    const button = node('button', '', 'bot');
    button.type = 'button';
    button.setAttribute('aria-current', String(bot === state.bot));
    const image = node('img'); image.src = `/${bot}.png`; image.alt = '';
    const copy = node('span');
    copy.append(node('b', info.name), node('small', info.caption));
    button.append(image, copy);
    button.addEventListener('click', () => { if ((state.bot !== bot || state.section) && canNavigate()) void open(state.guild, bot); });
    return button;
  }));
}
function canNavigate() {
  return !state.saving && (!Object.keys(state.patch).length || confirm('Перейти без сохранения изменений?'));
}
async function open(guild, bot = Object.keys(bots).find(key => guild.bots[key])) {
  const load = ++state.loading;
  directory.stop();
  el('content').hidden = false;
  Object.assign(state, { guild, bot, section: null, data: null, patch: {} });
  nav();
  const info = bots[bot];
  el('crumb-server').textContent = guild.name;
  el('crumb-bot').textContent = info.name;
  el('bot-title').textContent = info.name;
  el('bot-description').textContent = info.description;
  el('bot-type').textContent = info.type;
  el('settings-summary').textContent = info.summary;
  updateConnection(guild.bots[bot].online);
  el('form').hidden = true;
  el('reset').disabled = true;
  el('history').replaceChildren();
  notice();
  try {
    const data = await api(settingsPath());
    if (load !== state.loading) return;
    state.data = data;
    updateConnection(data.online);
    drawForm();
  } catch (error) {
    if (load === state.loading) notice(error.message);
  }
}
async function save(event) {
  event.preventDefault();
  if (!Object.keys(state.patch).length || state.saving || !el('form').reportValidity()) return;
  const path = settingsPath();
  const revision = state.data.revision;
  const patch = state.patch;
  state.saving = true;
  for (const { input } of state.inputs) input.disabled = true;
  notice();
  status();
  try {
    const result = await api(path, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ revision, patch }) });
    for (const [key, value] of Object.entries(patch)) state.data.values[key] = value ?? state.data.defaults[key];
    state.data.revision = result.revision;
    if (state.bot === 'economy') state.data.applied = result.revision;
    state.patch = {};
    state.data = await api(path).catch(() => state.data);
    drawForm();
  } catch (error) {
    notice(error.message);
    for (const { input } of state.inputs) input.disabled = false;
  } finally {
    state.saving = false;
    status();
  }
}
el('form').addEventListener('submit', save);
el('discard').addEventListener('click', () => { notice(); drawForm(); });
el('reset').addEventListener('click', () => {
  for (const { key, show } of state.inputs) {
    const value = state.data.defaults[key];
    show(value);
    if (state.data.values[key] !== value) state.patch[key] = null;
    else delete state.patch[key];
  }
  status();
});
function openDirectory(guild, section) {
  if (!guild.directory) { void open(guild); return; }
  state.loading++;
  Object.assign(state, { guild, section, bot: null, data: null, patch: {} });
  nav();
  el('content').hidden = true;
  directory.open(guild, section);
}
document.querySelectorAll('[data-directory]').forEach(button => button.addEventListener('click', () => {
  if (state.guild && state.section !== button.dataset.directory && canNavigate()) {
    openDirectory(state.guild, button.dataset.directory);
  }
}));
el('server').addEventListener('change', event => {
  const choice = state.servers.find(guild => guild.id === event.target.value);
  if (choice && canNavigate()) {
    if (state.section) openDirectory(choice, state.section);
    else void open(choice);
  }
  else event.target.value = state.guild.id;
});
window.addEventListener('beforeunload', event => {
  if (Object.keys(state.patch).length) event.preventDefault();
});
async function start() {
  const code = new URLSearchParams(location.hash.slice(1)).get('login');
  if (code) {
    history.replaceState(null, '', location.pathname + location.search);
    try {
      await api('/auth/code', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code }),
      });
    } catch (error) {
      el('login-error').textContent = error.message;
      el('login-error').hidden = false;
    }
  }
  try {
    const data = await api('/api/servers');
    Object.assign(state, { servers: data.servers, archive: data.archive });
    el('workspace').hidden = false;
    el('host-status').textContent = data.demo ? 'Локальное демо' : data.archive ? 'BotHost · Архив GitHub' : 'BotHost';
    const name = node('span', data.user.global_name || data.user.username);
    const logout = node('button', 'Выйти', 'button muted');
    logout.addEventListener('click', async () => {
      if (!canNavigate()) return;
      await api('/logout', { method: 'POST' });
      location.reload();
    });
    el('account').replaceChildren(name, ...(data.demo ? [] : [logout]));
    el('server').replaceChildren(...state.servers.map(guild => new Option(guild.name, guild.id)));
    el('content').hidden = !state.servers.length;
    el('empty').hidden = Boolean(state.servers.length);
    el('server').disabled = !state.servers.length;
    if (state.servers.length) await open(state.servers[0]);
    setInterval(async () => {
      if (document.hidden || !state.data || state.saving || Object.keys(state.patch).length) return;
      const path = settingsPath();
      const next = await api(path).catch(() => null);
      if (!next || state.saving || Object.keys(state.patch).length || path !== settingsPath()) return;
      updateConnection(next.online);
      if (next.revision !== state.data.revision) {
        state.data = next;
        drawForm();
      } else {
        state.data.applied = next.applied;
        state.data.history = next.history;
        history();
        status();
      }
    }, 5000);
  } catch (error) {
    if (error.status === 401) {
      el('login').hidden = false;
      const method = await api('/api/login').catch(() => ({}));
      el('login-oauth').hidden = !method.oauth;
    }
    else {
      el('startup').textContent = error.message;
      return;
    }
  }
  el('startup').hidden = true;
}
void start();
