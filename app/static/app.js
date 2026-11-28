const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const MIN_SPINNER_MS = 320; // даже мгновенный запрос даёт заметную реакцию кнопки

const api = async (method, path, body) => {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data && data.detail;
    throw new Error(Array.isArray(detail) ? detail.map((d) => d.msg).join('; ') : detail || `HTTP ${response.status}`);
  }
  return data;
};

// ---------- справочники для интерфейса

// Коды стран ISO 3166-1 alpha-2, названия подставляет браузер (Intl.DisplayNames).
const COUNTRY_CODES = (
  'AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ ' +
  'CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR ' +
  'GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP ' +
  'KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT ' +
  'MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW ' +
  'SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG ' +
  'UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW'
).split(' ');

const regionNames = (locale) => (typeof Intl.DisplayNames === 'function' ? new Intl.DisplayNames([locale], { type: 'region' }) : null);
const namesRu = regionNames('ru');
const namesEn = regionNames('en');
const flagEmoji = (code) => String.fromCodePoint(...[...code].map((c) => 127397 + c.charCodeAt(0)));

const COUNTRIES = COUNTRY_CODES.map((code) => {
  const ru = (namesRu && namesRu.of(code)) || code;
  const en = (namesEn && namesEn.of(code)) || code;
  return { code, name: ru, flag: flagEmoji(code), search: `${ru} ${en} ${code}`.toLowerCase() };
}).sort((a, b) => a.name.localeCompare(b.name, 'ru'));

const STREAM_TYPES = { regular: 'обычный', default: 'по умолчанию', forced: 'принудительный' };
const STREAM_SCHEMAS = { landings: 'офферы', redirect: 'редирект', action: 'действие' };

// ---------- анимации

// x-count="выражение" плавно «докручивает» число до нового значения (суффикс в data-suffix).
document.addEventListener('alpine:init', () => {
  Alpine.directive('count', (el, { expression }, { effect, evaluateLater }) => {
    const read = evaluateLater(expression);
    const suffix = el.dataset.suffix || '';
    let shown = null;
    let frame = null;
    let settle = null;
    const paint = (value) => {
      el.textContent = `${Math.round(value)}${suffix}`;
    };
    effect(() =>
      read((raw) => {
        const target = Number(raw) || 0;
        if (shown === null || reduceMotion) {
          shown = target;
          paint(target);
          return;
        }
        const from = shown;
        const started = performance.now();
        const duration = 450;
        cancelAnimationFrame(frame);
        clearTimeout(settle);
        const step = (now) => {
          const t = Math.min(1, (now - started) / duration);
          shown = from + (target - from) * (1 - Math.pow(1 - t, 3));
          paint(shown);
          if (t < 1) frame = requestAnimationFrame(step);
        };
        frame = requestAnimationFrame(step);
        // в фоновой вкладке кадры не рисуются: гарантируем итоговое значение
        settle = setTimeout(() => {
          shown = target;
          paint(target);
        }, duration + 80);
      }),
    );
  });
});

// FLIP: строки таблицы плавно «переезжают» на новое место при пересортировке.
const flip = {
  snapshot(root) {
    const tops = new Map();
    root.querySelectorAll('[data-flip]').forEach((el) => tops.set(el.dataset.flip, el.getBoundingClientRect().top));
    return tops;
  },
  play(root, before) {
    if (reduceMotion) return;
    root.querySelectorAll('[data-flip]').forEach((el) => {
      const previous = before.get(el.dataset.flip);
      if (previous === undefined) return;
      const shift = previous - el.getBoundingClientRect().top;
      if (Math.abs(shift) < 1) return;
      el.animate([{ transform: `translateY(${shift}px)` }, { transform: 'translateY(0)' }], {
        duration: 340,
        easing: 'cubic-bezier(.22,.61,.36,1)',
      });
    });
  },
};

// ---------- поле с автокомплитом по офферам

function offerPicker() {
  return {
    query: '',
    results: [],
    open: false,
    picked: null,
    active: 0,
    timer: null,
    onInput() {
      this.picked = null;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.search(), 250);
    },
    async search() {
      if (this.picked) return; // оффер уже выбран, список не нужен
      try {
        this.results = await api('GET', `/offers?limit=10&q=${encodeURIComponent(this.query)}`);
        this.active = 0;
        this.open = this.results.length > 0;
      } catch (e) {
        this.results = [];
        this.open = false;
      }
    },
    onKey(event) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (!this.open) return this.search();
        const step = event.key === 'ArrowDown' ? 1 : -1;
        this.active = Math.max(0, Math.min(this.results.length - 1, this.active + step));
        this.$nextTick(() => {
          const row = this.$el.querySelector('.offer-list li.active');
          if (row) row.scrollIntoView({ block: 'nearest' });
        });
      } else if (event.key === 'Enter' && this.open && this.results[this.active]) {
        event.preventDefault();
        this.pick(this.results[this.active]);
      } else if (event.key === 'Escape') {
        this.open = false;
      }
    },
    // в Keitaro название оффера обычно уже начинается с его ID
    label(offer) {
      return offer.name.startsWith(String(offer.id)) ? offer.name : `${offer.id} ${offer.name}`;
    },
    pick(offer) {
      this.picked = offer;
      this.query = this.label(offer);
      this.open = false;
    },
    reset() {
      this.picked = null;
      this.query = '';
      this.results = [];
      this.open = false;
    },
  };
}

// ---------- приложение

function app() {
  return {
    tab: 'create',
    busy: false,
    loading: null, // ключ действия, у чьей кнопки сейчас крутится индикатор
    _runId: 0,
    toast: null,
    toastShown: false,
    meta: null,
    form: { name: '', geo: [] },
    geo: { open: false, query: '', active: 0 },
    created: null,
    campaigns: [],
    selected: '',
    campaignOpen: false,
    campaignActive: 0,
    state: null,
    confirmUi: { open: false, text: '', yes: 'Продолжить' },

    async init() {
      try {
        this.meta = await api('GET', '/meta');
      } catch (e) {
        this.notify('error', e.message);
      }
      await this.loadCampaigns();
    },

    // ---- общее
    go(tab) {
      this.tab = tab;
      this.closeMenus();
    },
    closeMenus() {
      this.geo.open = false;
      this.campaignOpen = false;
    },
    onEscape() {
      if (this.confirmUi.open) this.answer(false);
      else this.closeMenus();
    },

    notify(kind, text) {
      this.toast = { kind, text };
      this.toastShown = true;
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => (this.toastShown = false), kind === 'error' ? 9000 : 4500);
    },

    async run(action, key = null) {
      const token = ++this._runId;
      const started = performance.now();
      this.busy = true;
      this.loading = key;
      try {
        return await action();
      } catch (e) {
        this.notify('error', e.message);
      } finally {
        const release = () => {
          if (token === this._runId) {
            this.busy = false;
            this.loading = null;
          }
        };
        const rest = MIN_SPINNER_MS - (performance.now() - started);
        if (rest > 0) setTimeout(release, rest);
        else release();
      }
    },
    isLoading(key) {
      return this.loading === key;
    },

    // свой диалог подтверждения вместо системного confirm()
    ask(text, yes = 'Продолжить') {
      return new Promise((resolve) => {
        this.confirmUi = { open: true, text, yes };
        this._resolveAsk = resolve;
      });
    },
    answer(value) {
      if (!this.confirmUi.open) return;
      this.confirmUi.open = false;
      const resolve = this._resolveAsk;
      this._resolveAsk = null;
      if (resolve) resolve(value);
    },
    async canDiscard(text) {
      return !this.state || !this.state.dirty || (await this.ask(text));
    },

    // ---- справочники интерфейса
    typeLabel(type) {
      return STREAM_TYPES[type] || type;
    },
    schemaLabel(schema) {
      return STREAM_SCHEMAS[schema] || schema;
    },
    flagOf(code) {
      return flagEmoji(code);
    },

    // ---- гео (выпадающий список с чекбоксами)
    get geoFiltered() {
      const query = this.geo.query.trim().toLowerCase();
      return query ? COUNTRIES.filter((country) => country.search.includes(query)) : COUNTRIES;
    },
    toggleGeoMenu() {
      this.geo.open = !this.geo.open;
      if (this.geo.open) {
        this.geo.active = 0;
        this.$nextTick(() => {
          const input = document.getElementById('geo-search');
          if (input) input.focus();
        });
      }
    },
    toggleGeo(code) {
      const index = this.form.geo.indexOf(code);
      if (index >= 0) this.form.geo.splice(index, 1);
      else this.form.geo.push(code);
    },
    geoKey(event) {
      const list = this.geoFiltered;
      const inSearch = event.target.id === 'geo-search';
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (!this.geo.open) return this.toggleGeoMenu();
        const step = event.key === 'ArrowDown' ? 1 : -1;
        this.geo.active = Math.max(0, Math.min(list.length - 1, this.geo.active + step));
        this.$nextTick(() => {
          const row = document.querySelector('#geo-list li.active');
          if (row) row.scrollIntoView({ block: 'nearest' });
        });
      } else if (event.key === 'Enter') {
        event.preventDefault();
        if (!this.geo.open) return this.toggleGeoMenu();
        if (list[this.geo.active]) this.toggleGeo(list[this.geo.active].code);
      } else if (event.key === ' ' && !inSearch) {
        event.preventDefault();
        this.toggleGeoMenu();
      } else if (event.key === 'Backspace' && inSearch && !this.geo.query && this.form.geo.length) {
        this.form.geo.pop();
      }
    },

    // ---- создаватор
    async createCampaign(picker) {
      const result = await this.run(
        () => api('POST', '/campaigns', { name: this.form.name, geo: this.form.geo, offer_id: picker.picked.id }),
        'create',
      );
      if (!result) return;
      this.created = result.campaign;
      this.form = { name: '', geo: [] };
      picker.reset();
      await this.loadCampaigns();
    },
    get canCreate() {
      return this.form.name.trim() && this.form.geo.length;
    },

    openInEditor(campaignId) {
      this.go('editor');
      this.selected = String(campaignId);
      this.state = null;
      return this.fetchStreams(true);
    },

    // ---- выбор кампании (свой селект)
    get selectedCampaign() {
      return this.campaigns.find((campaign) => String(campaign.id) === this.selected) || null;
    },
    toggleCampaignMenu() {
      this.campaignOpen = !this.campaignOpen;
      if (this.campaignOpen) {
        this.campaignActive = Math.max(0, this.campaigns.findIndex((campaign) => String(campaign.id) === this.selected));
      }
    },
    campaignKey(event) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (!this.campaignOpen) return this.toggleCampaignMenu();
        const step = event.key === 'ArrowDown' ? 1 : -1;
        this.campaignActive = Math.max(0, Math.min(this.campaigns.length - 1, this.campaignActive + step));
        this.$nextTick(() => {
          const row = document.querySelector('#campaign-list li.active');
          if (row) row.scrollIntoView({ block: 'nearest' });
        });
      } else if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        if (!this.campaignOpen) return this.toggleCampaignMenu();
        if (this.campaigns[this.campaignActive]) this.selectCampaign(this.campaigns[this.campaignActive]);
      }
    },
    async loadCampaigns() {
      const list = await this.run(() => api('GET', '/campaigns'), 'refresh');
      if (list) this.campaigns = list;
    },
    async selectCampaign(campaign) {
      this.campaignOpen = false;
      if (String(campaign.id) === this.selected && this.state) return;
      if (!(await this.canDiscard('В текущей кампании есть неопубликованные изменения. Переключиться и сбросить их?'))) return;
      this.selected = String(campaign.id);
      this.state = null;
      await this.fetchStreams(true); // потоки подгружаются сразу, отдельная кнопка не нужна
    },

    // ---- редактор
    get streamsLoading() {
      return this.loading === 'fetch' && !this.state;
    },
    get dirtyCount() {
      return this.state ? this.state.streams.filter((stream) => stream.dirty).length : 0;
    },

    setState(state) {
      const area = document.querySelector('.streams');
      const before = area ? flip.snapshot(area) : null;
      this.state = state;
      if (before) this.$nextTick(() => flip.play(area, before));
    },

    async fetchStreams(skipConfirm = false) {
      if (!this.selected) return;
      if (!skipConfirm && !(await this.canDiscard('Загрузка потоков сбросит неопубликованные изменения. Продолжить?'))) return;
      const state = await this.run(() => api('POST', `/campaigns/${this.selected}/fetch`), 'fetch');
      if (state) this.setState(state);
    },

    async pushAll() {
      const state = await this.run(() => api('POST', `/campaigns/${this.selected}/push`), 'pushAll');
      if (state) {
        this.setState(state);
        this.notify('info', 'Изменения опубликованы в Keitaro');
      }
    },

    applyStream(updated) {
      const area = document.querySelector('.streams');
      const before = area ? flip.snapshot(area) : null;
      this.state.streams = this.state.streams.map((stream) => (stream.id === updated.id ? updated : stream));
      this.state.dirty = this.state.streams.some((stream) => stream.dirty);
      (updated.notices || []).forEach((text) => this.notify('info', text));
      if (before) this.$nextTick(() => flip.play(area, before));
    },

    async streamAction(stream, method, path, { body, key, ok } = {}) {
      const updated = await this.run(() => api(method, `/streams/${stream.id}${path}`, body), key);
      if (!updated) return;
      this.applyStream(updated);
      if (ok) this.notify('info', ok);
    },

    addOffer(stream, picker) {
      if (!picker.picked) return;
      const offerId = picker.picked.id;
      picker.reset();
      return this.streamAction(stream, 'POST', '/offers', { body: { offer_id: offerId }, key: `add:${stream.id}` });
    },
    removeOffer(stream, offer) {
      return this.streamAction(stream, 'DELETE', `/offers/${offer.offer_id}`, { key: `rm:${stream.id}:${offer.offer_id}` });
    },
    restoreOffer(stream, offer) {
      return this.streamAction(stream, 'POST', `/offers/${offer.offer_id}/restore`, { key: `back:${stream.id}:${offer.offer_id}` });
    },
    togglePin(stream, offer) {
      return this.streamAction(stream, offer.pinned ? 'DELETE' : 'POST', `/offers/${offer.offer_id}/pin`, {
        key: `pin:${stream.id}:${offer.offer_id}`,
      });
    },
    cancelStream(stream) {
      return this.streamAction(stream, 'POST', '/cancel', { key: `cancel:${stream.id}` });
    },
    pushStream(stream) {
      return this.streamAction(stream, 'POST', '/push', { key: `push:${stream.id}`, ok: 'Поток опубликован в Keitaro' });
    },
  };
}
