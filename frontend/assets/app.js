/**
 * 学区智能地图 v1.7 · 前端主逻辑（小学专场）
 * - 右栏 = 全城小学按综合分（rank_score）降序全量列表，虚拟滚动
 * - 地图默认空：点右栏某校才画该校几何，最多 5 所，第 6 所替换最早
 * - AI 研判 = 右侧常驻面板，三入口（单校 / 落点 / 资料补全）
 * - 无内联假数据、无硬编码 Key；一切结论来自后端接口
 */
import { api } from './api.js?v=3.0';

/* ================= 状态 ================= */
const S = {
  config: null,
  city: null,
  sel: [],                       // 已加入条件的学校 id
  radius: 2000,
  net: true,
  allSchools: [],                // /api/schools 全量（310）
  byId: new Map(),
  shown: [],                     // [{schoolId, block}] 最多 5，顺序=加入顺序
  selectedSchoolId: null,
  hoverSchoolId: null,
  residences: [],
  allResidences: [],
  resHits: new Set(),
  red: false,
  redResult: new Map(),
  testCounts: { in: 0, estimate: 0, out: 0, unknown: 0 },
  mode: '2d',
  rightMode: 'rank',             // rank | cond
  rankFilter: 'all',
  rankQ: '',
  expanded: new Set(),
  vstate: { off: [], total: 0 },
  catalog: null,
  dirAll: [],
  dirOpen: false,
  dirFilter: 'all',
  dirQ: '',
  dirOpenMap: {},
  picker: { open: false, items: [], idx: -1, seq: 0 },
  ai: { open: false, mode: 'general', status: 'idle', input: '', schoolIds: [], point: null },
  lastFly: null,
  missingCoords: 0,
  candidate: null,               // {poly, label}
  booted: false,
};

const RANK_BASE_H = 46;
const RANK_EXP_H = 176;
const MAX_SHOWN = 5;

/* ================= 等级 ================= */
const LEVEL_META = {
  A: { label: '四至', color: '#1D4ED8', fill: 0.16, weight: 2, dashed: false },
  B: { label: '描点', color: '#1D4ED8', fill: 0.16, weight: 2, dashed: false },
  C: { label: '清单估算', color: '#EA580C', fill: 0.14, weight: 1.5, dashed: true },
  D: { label: '无资料', color: '#64748B', fill: 0.10, weight: 1.2, dashed: true },
};
const RES_COLOR = '#15803D';

/* ================= DOM ================= */
const $ = (id) => document.getElementById(id);
const els = {
  cityName: $('cityName'), cityBtn: $('cityBtn'), cityPanel: $('cityPanel'),
  cityQ: $('cityQ'), hotBox: $('hotBox'), cityList: $('cityList'),
  q: $('q'), tip: $('tip'), chips: $('chips'), addBtn: $('addBtn'), picker: $('picker'), searchbox: $('searchbox'),
  cbP: $('cbP'), cbJ: $('cbJ'), seg: $('seg'), resNote: $('resNote'), hits: $('hits'),
  mapVeil: $('mapVeil'), veilTitle: $('veilTitle'), veilText: $('veilText'), mapEmpty: $('mapEmpty'),
  btn2d: $('btn2d'), btn3d: $('btn3d'), btnCity: $('btnCity'), btnRed: $('btnRed'), btnClear: $('btnClear'),
  legend: $('legend'), toast: $('toast'),
  errBar: $('errBar'), errText: $('errText'), errRetry: $('errRetry'),
  blockDetail: $('blockDetail'), bdTitle: $('bdTitle'), bdSub: $('bdSub'), bdActions: $('bdActions'),
  bdBanner: $('bdBanner'), bdBody: $('bdBody'), bdClose: $('bdClose'),
  rightPanel: $('rightPanel'), rightSeg: $('rightSeg'), listCount: $('listCount'), condBadge: $('condBadge'),
  rightCollapse: $('rightCollapse'),
  rankQ: $('rankQ'), rankFilters: $('rankFilters'), rightNote: $('rightNote'), ranklist: $('ranklist'),
  rf: $('rf'), rightToggle: $('rightToggle'),
  dirToggle: $('dirToggle'), dirPanel: $('dirPanel'), dirFilters: $('dirFilters'), dirQ: $('dirQ'),
  dirList: $('dirList'), dirSummary: $('dirSummary'),
  cntAll: $('cntAll'), cntOfficial: $('cntOfficial'), cntEstimate: $('cntEstimate'),
  cntNone: $('cntNone'), cntPending: $('cntPending'),
  aiDock: $('aiDock'), aiBtn: $('aiBtn'), aiClose: $('aiClose'), aiMode: $('aiMode'), aiInput: $('aiInput'),
  swNet: $('swNet'), aiGo: $('aiGo'), aiNotice: $('aiNotice'), aiSteps: $('aiSteps'),
  aiSummary: $('aiSummary'), aiConf: $('aiConf'), aiFindings: $('aiFindings'), aiSources: $('aiSources'),
  aiError: $('aiError'), aiErrorText: $('aiErrorText'), aiRetry: $('aiRetry'),
  dotMap: $('dotMap'), dotSearch: $('dotSearch'), dotAi: $('dotAi'),
  txtMap: $('txtMap'), txtSearch: $('txtSearch'), txtAi: $('txtAi'),
  footVersion: $('footVersion'), footNote: $('footNote'),
};
els.countIn = document.querySelector('[data-count="in"]');
els.countEstimate = document.querySelector('[data-count="estimate"]');
els.countOut = document.querySelector('[data-count="out"]');
els.countUnknown = document.querySelector('[data-count="unknown"]');

let map = null;
let overlays = [];              // [{schoolId, poly, dot, label, labelEl, block}]
let prismLayer = null;
let prismMeshes = [];

/* ================= 工具 ================= */
function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}
function debounce(fn, ms) {
  let t = null;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
function hexToRgba(hex, alpha) {
  const h = hex.replace('#', '');
  const n = parseInt(h.length === 3 ? h.split('').map((x) => x + x).join('') : h, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}
let toastT = null;
function toast(html, ms = 3200) {
  els.toast.innerHTML = html;
  els.toast.classList.add('show');
  clearTimeout(toastT);
  toastT = setTimeout(() => els.toast.classList.remove('show'), ms);
}
function fmtScore(n) { return Number(n).toFixed(1); }
function levelBadge(lv) {
  if (lv && LEVEL_META[lv]) {
    return `<span class="level-badge lv-${lv.toLowerCase()}">${LEVEL_META[lv].label}</span>`;
  }
  return '<span class="level-badge lv-d">待核</span>';
}

/* ================= 地图 ================= */
function loadAMap(key, secret) {
  return new Promise((resolve, reject) => {
    if (window.AMap) { resolve(window.AMap); return; }
    window._AMapSecurityConfig = { securityJsCode: secret || '' };
    const s = document.createElement('script');
    s.src = `https://webapi.amap.com/maps?v=2.0&key=${encodeURIComponent(key)}`;
    s.onload = () => (window.AMap ? resolve(window.AMap) : reject(new Error('高德 JS 未挂载')));
    s.onerror = () => reject(new Error('高德 JS 加载失败（Key 或网络问题）'));
    document.head.appendChild(s);
  });
}
function showMapVeil(t, x) { els.veilTitle.textContent = t; els.veilText.textContent = x; els.mapVeil.hidden = false; }
function hideMapVeil() { els.mapVeil.hidden = true; }
function waitForSize(el, timeout = 3000) {
  return new Promise((resolve) => {
    const t0 = Date.now();
    (function tick() {
      if (el.clientWidth > 0 && el.clientHeight > 0) return resolve();
      if (Date.now() - t0 > timeout) return resolve();
      requestAnimationFrame(tick);
    })();
  });
}

async function initMap() {
  const cfg = S.config;
  if (!cfg || !cfg.map_ready) {
    showMapVeil('地图未就绪', '未配置高德 JS Key，底图暂不可用；名单与检索功能不受影响。');
    return;
  }
  try {
    const AMap = await loadAMap(cfg.js_key, cfg.js_secret);
    const el = $('map');
    await waitForSize(el);
    const c = cfg.default_city;
    map = new AMap.Map('map', {
      zoom: (c && c.zoom) || 12,
      center: (c && c.center) || [113.625, 34.74],
      viewMode: '3D',
      pitch: 0,
      bearing: 0,
      resizeEnable: true,
      mapStyle: 'amap://styles/whitesmoke',
    });
    const doResize = () => { if (map && typeof map.resize === 'function') map.resize(); };
    requestAnimationFrame(() => setTimeout(doResize, 120));
    map.on('complete', doResize);
    window.addEventListener('resize', debounce(doResize, 150));
    map.on('click', onMapClick);
    bindMapDomClick();
    map.on('zoomend', syncLabels);
    map.on('moveend', syncLabels);
    hideMapVeil();
    await drawDistricts();
  } catch (e) {
    showMapVeil('底图加载失败', e.message || '请稍后重试');
  }
}

/* ================= 区界（首屏背景，不算“几何”） ================= */
const GCJ_A = 6378245.0;
const GCJ_EE = 0.00669342162296594323;
function outOfChina(lng, lat) { return !(lng > 73.66 && lng < 135.05 && lat > 3.86 && lat < 53.55); }
function tLat(x, y) {
  let r = -100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
  r += (20 * Math.sin(6 * x * Math.PI) + 20 * Math.sin(2 * x * Math.PI)) * 2 / 3;
  r += (20 * Math.sin(y * Math.PI) + 40 * Math.sin(y / 3 * Math.PI)) * 2 / 3;
  r += (160 * Math.sin(y / 12 * Math.PI) + 320 * Math.sin(y * Math.PI / 30)) * 2 / 3;
  return r;
}
function tLng(x, y) {
  let r = 300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
  r += (20 * Math.sin(6 * x * Math.PI) + 20 * Math.sin(2 * x * Math.PI)) * 2 / 3;
  r += (20 * Math.sin(x * Math.PI) + 40 * Math.sin(x / 3 * Math.PI)) * 2 / 3;
  r += (150 * Math.sin(x / 12 * Math.PI) + 300 * Math.sin(x / 30 * Math.PI)) * 2 / 3;
  return r;
}
function wgs2gcj(lng, lat) {
  if (outOfChina(lng, lat)) return [lng, lat];
  let dLat = tLat(lng - 105, lat - 35);
  let dLng = tLng(lng - 105, lat - 35);
  const radLat = lat / 180 * Math.PI;
  let magic = Math.sin(radLat);
  magic = 1 - GCJ_EE * magic * magic;
  const sq = Math.sqrt(magic);
  dLat = (dLat * 180) / ((GCJ_A * (1 - GCJ_EE)) / (magic * sq) * Math.PI);
  dLng = (dLng * 180) / (GCJ_A / sq * Math.cos(radLat) * Math.PI);
  return [lng + dLng, lat + dLat];
}

let districtPolys = [];
async function drawDistricts() {
  if (!map || districtPolys.length) return;
  let data;
  try {
    data = await api.districts(S.city?.name || '郑州');
  } catch (_) { return; }
  const AMap = window.AMap;
  const conv = (data.coord_sys || 'wgs84') !== 'gcj02';
  (data.districts || []).forEach((d) => {
    (d.rings || []).forEach((ring) => {
      if (!ring || ring.length < 3) return;
      const path = ring.map((p) => (conv ? wgs2gcj(p[0], p[1]) : [p[0], p[1]]));
      const poly = new AMap.Polygon({
        path,
        fillOpacity: 0,
        strokeColor: '#7C8DA6',
        strokeWeight: 1.2,
        strokeStyle: 'dashed',
        strokeOpacity: 0.85,
        cursor: 'default',
        bubble: false,
        zIndex: 10,
      });
      map.add(poly);
      districtPolys.push(poly);
    });
  });
  if (typeof map.setFitView === 'function' && districtPolys.length) {
    try { map.setFitView(districtPolys, false, [30, 30, 30, 30], 14); } catch (_) { /* ignore */ }
  }
}

/* ================= 几何绘制（只画已展示学校） ================= */
function clearOverlays() {
  if (map && overlays.length) {
    overlays.forEach((o) => {
      const rm = [o.poly, o.dot, o.label].filter(Boolean);
      if (rm.length) map.remove(rm);
    });
  }
  overlays = [];
  if (prismLayer) { try { map && map.remove(prismLayer); } catch (_) { /* ignore */ } prismLayer = null; prismMeshes = []; }
}

function polyStyle(block, state) {
  const lv = block.level || 'A';
  const meta = LEVEL_META[lv] || LEVEL_META.A;
  let fillOpacity = meta.fill;
  let weight = meta.weight;
  if (state === 'hover') { fillOpacity = Math.min(fillOpacity + 0.06, 0.26); weight = Math.max(weight, 2); }
  if (state === 'selected') { fillOpacity = Math.min(fillOpacity + 0.08, 0.3); weight = Math.max(weight, 2.5); }
  return {
    fillColor: meta.color,
    fillOpacity,
    strokeColor: meta.color,
    strokeWeight: weight,
    strokeStyle: meta.dashed ? 'dashed' : 'solid',
  };
}

function drawShown() {
  clearOverlays();
  if (!map) { updateEmptyState(); return; }
  const AMap = window.AMap;
  S.shown.forEach((rec) => {
    const block = rec.block;
    const school = S.byId.get(rec.schoolId) || {};
    let poly = null;
    let labelEl = null;
    let label = null;
    let point = null;

    if (block && (block.poly || []).length >= 3) {
      const path = block.poly.map((p) => [p[0], p[1]]);
      const st = polyStyle(block, rec.schoolId === S.selectedSchoolId ? 'selected' : 'normal');
      poly = new AMap.Polygon({
        path, ...st, cursor: 'pointer', zIndex: block.level === 'D' ? 8 : 12,
      });
      poly.on('click', () => showSchool(rec.schoolId));
      poly.on('mouseover', () => setHover(rec.schoolId));
      poly.on('mouseout', () => setHover(null));
      map.add(poly);
      point = blockCenter(path);
      labelEl = document.createElement('div');
      labelEl.className = `block-label lv-${(block.level || 'A').toLowerCase()}`;
      labelEl.dataset.schoolId = String(rec.schoolId);
      labelEl.textContent = block.level === 'C' ? `估算 · ${block.school_name || school.name || ''}`
        : block.level === 'D' ? `无资料 · ${block.school_name || school.name || ''}`
          : (block.school_name || school.name || '');
      label = new AMap.Marker({ position: point, anchor: 'bottom-center', content: labelEl, offset: new AMap.Pixel(0, 0) });
      const lc = typeof label.getContainer === 'function' ? label.getContainer() : null;
      if (lc) lc.style.pointerEvents = 'none';
      map.add(label);
    }

    if (school.lng != null && school.lat != null) {
      const dotEl = document.createElement('div');
      dotEl.className = 'mk-school';
      dotEl.dataset.schoolId = String(rec.schoolId);
      const dot = new AMap.Marker({ position: [school.lng, school.lat], anchor: 'center', content: dotEl, zIndex: 20 });
      map.add(dot);
      overlays.push({ schoolId: rec.schoolId, poly, dot, label, labelEl, block });
      if (!point) point = [school.lng, school.lat];
    } else if (poly) {
      overlays.push({ schoolId: rec.schoolId, poly, dot: null, label, labelEl, block });
    }
  });
  buildPrism();
  syncLabels();
  updateEmptyState();
}

function blockCenter(path) {
  const n = path.length || 1;
  return [path.reduce((a, p) => a + p[0], 0) / n, path.reduce((a, p) => a + p[1], 0) / n];
}

function syncLabels() {
  overlays.forEach((o) => {
    if (!o.labelEl) return;
    const show = o.schoolId === S.selectedSchoolId || o.schoolId === S.hoverSchoolId;
    o.labelEl.classList.toggle('show', show);
    o.labelEl.classList.toggle('sel', o.schoolId === S.selectedSchoolId);
  });
}

function applyStates() {
  overlays.forEach((o) => {
    if (!o.poly) return;
    const state = o.schoolId === S.selectedSchoolId ? 'selected'
      : o.schoolId === S.hoverSchoolId ? 'hover' : 'normal';
    o.poly.setOptions(polyStyle(o.block, state));
    if (state === 'selected' && typeof o.poly.bringToFront === 'function') o.poly.bringToFront();
  });
  syncLabels();
}

function setHover(schoolId) {
  if (S.hoverSchoolId === schoolId) return;
  S.hoverSchoolId = schoolId;
  applyStates();
  els.ranklist.querySelectorAll('.ritem').forEach((el) => {
    el.classList.toggle('hov', +el.dataset.schoolId === schoolId);
  });
}

function buildPrism() {
  prismMeshes = [];
  if (!map || !window.AMap) return;
  const AMap = window.AMap;
  const Layer = AMap.Object3DLayer;
  const Prism = (AMap.Object3D && AMap.Object3D.Prism) || AMap.Prism;
  if (!Layer || !Prism) return;
  try {
    prismLayer = new Layer();
    overlays.forEach((o) => {
      if (!o.block || (o.block.poly || []).length < 3) return;
      const mesh = new Prism({
        path: o.block.poly.map((p) => [p[0], p[1]]),
        height: 26,
        color: hexToRgba((LEVEL_META[o.block.level] || LEVEL_META.A).color, 0.32),
      });
      prismMeshes.push(mesh);
      prismLayer.add(mesh);
    });
    map.add(prismLayer);
    if (prismLayer.setVisible) prismLayer.setVisible(S.mode === '3d');
  } catch (_) {
    prismLayer = null; prismMeshes = [];
  }
}

function updateEmptyState() {
  const none = S.shown.length === 0;
  els.mapEmpty.hidden = !none;
}

/* ================= 已展示学校管理 ================= */
async function fetchBlock(schoolId) {
  if (!S.city?.name) return null;
  try {
    const data = await api.blocks(S.city.name, [schoolId], 'primary');
    const b = (data.blocks || [])[0] || null;
    if (!b) return null;
    const poly = b.poly || [];
    if (poly.length < 3) return null;          // 无几何：走“无资料”详情，不画形状
    b.poly = poly;
    b.level = b.level || 'A';
    return b;
  } catch (e) {
    if (!['BLOCK_NOT_READY', 'NOT_FOUND', 'NO_GEOM'].includes(e.code)) {
      showError('划片几何加载失败：' + e.message, () => showSchool(schoolId));
    }
    return null;
  }
}

async function showSchool(id) {
  const school = S.byId.get(id) || S.dirAll.find((x) => x.id === id);
  if (school && !S.byId.has(id)) S.byId.set(id, school);
  let rec = S.shown.find((x) => x.schoolId === id);
  if (!rec) {
    rec = { schoolId: id, block: null };
    S.shown.push(rec);
    while (S.shown.length > MAX_SHOWN) S.shown.shift();
    rec.block = await fetchBlock(id);
  }
  S.selectedSchoolId = id;
  drawShown();
  if (rec.block) {
    flyToBlock(rec.block);
    openDetail(rec.block, id);
  } else {
    flyToPoint(school);
    openMissingDetail(id);
    if (!school || school.lng == null) toast('该校缺坐标，暂不上图；可在详情里复制检索词找 2026 原文');
  }
  if (!S.sel.includes(id)) { S.sel.push(id); paintChips(); }
  syncRowStates();
  renderCondList();
  runSearch();
}

function removeShown(id) {
  S.shown = S.shown.filter((x) => x.schoolId !== id);
  if (S.selectedSchoolId === id) S.selectedSchoolId = null;
  drawShown();
  syncRowStates();
}

function clearShown() {
  S.shown = [];
  S.selectedSchoolId = null;
  S.candidate = null;
  clearOverlays();
  closeDetail();
  syncRowStates();
  updateEmptyState();
}

function flyToPoint(school) {
  if (!map || !school || school.lng == null || school.lat == null) return false;
  map.setZoomAndCenter(15, [school.lng, school.lat]);
  S.lastFly = { schoolId: school.id, level: null, missing: true };
  return true;
}

function flyToBlock(block) {
  if (!map) return;
  const o = overlays.find((x) => x.schoolId === block.school_id);
  if (o && o.poly && typeof map.setFitView === 'function') {
    map.setFitView([o.poly], false, [110, 110, 110, 110], 16);
  } else if ((block.poly || []).length >= 3) {
    map.setZoomAndCenter(15, blockCenter(block.poly));
  } else if (block.school_lng != null) {
    map.setZoomAndCenter(15, [block.school_lng, block.school_lat]);
  }
  S.lastFly = { schoolId: block.school_id, level: block.level || 'A' };
}

function fitCity() {
  if (!map) return;
  if (S.city?.center) {
    map.setZoomAndCenter(S.city.zoom || 12, S.city.center);
    return;
  }
  const lngs = [];
  const lats = [];
  S.byId.forEach((s) => { if (s.lng != null) { lngs.push(s.lng); lats.push(s.lat); } });
  if (!lngs.length) return;
  try {
    map.setBounds(new window.AMap.Bounds(
      [Math.min(...lngs), Math.min(...lats)], [Math.max(...lngs), Math.max(...lats)]),
      false, [40, 40, 40, 40]);
  } catch (_) { /* ignore */ }
}

function setMode(mode) {
  S.mode = mode === '3d' ? '3d' : '2d';
  if (map) {
    map.setPitch(S.mode === '3d' ? 52 : 0);
    if (typeof map.setRotation === 'function') map.setRotation(S.mode === '3d' ? 28 : 0);
  }
  if (prismLayer && prismLayer.setVisible) prismLayer.setVisible(S.mode === '3d');
  els.btn2d.classList.toggle('on', S.mode === '2d');
  els.btn3d.classList.toggle('on', S.mode === '3d');
  els.btn2d.setAttribute('aria-pressed', String(S.mode === '2d'));
  els.btn3d.setAttribute('aria-pressed', String(S.mode === '3d'));
}

/* ================= 右栏：全量排名（虚拟滚动） ================= */
function rankFiltered() {
  const allow = { all: null, official: ['A', 'B'], estimate: ['C'], none: ['D'], pending: [null] }[S.rankFilter];
  const kw = S.rankQ.trim();
  return S.allSchools.filter((s) => {
    if (allow && !allow.includes(s.level)) return false;
    if (!kw) return true;
    return (s.name || '').includes(kw) || (s.short_name || '').includes(kw) || (s.district || '').includes(kw);
  });
}

function scorePartsHtml(s) {
  return `<div class="score-parts">${(s.parts || []).map((p) => `
    <div class="spline" data-part="${p.key}">
      <b>${escapeHtml(p.label)}</b>
      <span class="sv">${fmtScore(p.score)} / ${p.max}</span>
      <span class="sb">${escapeHtml(p.basis || '')}</span>
    </div>`).join('')}</div>`;
}

function rowHtml(s) {
  const sel = s.id === S.selectedSchoolId ? 'sel' : '';
  const hov = s.id === S.hoverSchoolId ? 'hov' : '';
  const exp = S.expanded.has(s.id);
  const flag = s.level === 'D' ? '<span class="level-flag" aria-label="无资料">!</span>' : '';
  return `<div class="rrow" data-school-id="${s.id}" style="height:${exp ? RANK_EXP_H : RANK_BASE_H}px;overflow:hidden">
    <div class="ritem rank ${sel} ${hov} ${exp ? 'expanded' : ''}" data-school-id="${s.id}" data-rank="${s.rank}" data-score="${fmtScore(s.score)}" data-level="${s.level || 'none'}" tabindex="0" role="button" aria-label="第${s.rank}名 ${escapeHtml(s.name)} 综合分${fmtScore(s.score)}">
      <span class="rk">${s.rank}</span>
      <span class="score" data-score>${fmtScore(s.score)}</span>
      <div class="rcol">
        <span class="nm">${escapeHtml(s.short_name || s.name)}</span>
        <span class="rmeta">${escapeHtml(s.district || '')}</span>
      </div>
      ${levelBadge(s.level)}${flag}
    </div>
    ${exp ? scorePartsHtml(s) : ''}
  </div>`;
}

function renderRankList() {
  const items = rankFiltered();
  els.listCount.textContent = ` · ${items.length} 所`;
  if (!S.allSchools.length) {
    els.ranklist.innerHTML = '<div class="rskel" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i></div>';
    return;
  }
  if (!items.length) {
    els.ranklist.innerHTML = '<div class="empty"><b>没有匹配的学校</b><br>换个关键词，或把筛选切回「全部」</div>';
    return;
  }
  const off = [];
  let total = 0;
  items.forEach((s) => { off.push(total); total += S.expanded.has(s.id) ? RANK_EXP_H : RANK_BASE_H; });
  S.vstate = { off, total, items };
  els.ranklist.innerHTML = `<div class="vlist" style="height:${total}px"><div class="vrows"></div></div>`;
  paintRankWindow(true);
}

function paintRankWindow(force = false) {
  const { off, total, items } = S.vstate;
  if (!items || !items.length) return;
  const rows = els.ranklist.querySelector('.vrows');
  if (!rows) return;
  const st = els.ranklist.scrollTop;
  const vh = els.ranklist.clientHeight || 640;
  let start = 0;
  while (start < off.length - 1 && off[start] + (S.expanded.has(items[start].id) ? RANK_EXP_H : RANK_BASE_H) < st) start += 1;
  start = Math.max(0, start - 2);
  let end = start;
  while (end < off.length && off[end] < st + vh + 240) end += 1;
  start = Math.max(0, start);
  rows.style.transform = `translateY(${off[start]}px)`;
  rows.innerHTML = items.slice(start, end).map(rowHtml).join('');
  bindRows(rows);
  if (force) els.ranklist.scrollTop = Math.min(els.ranklist.scrollTop, total);
}

function bindRows(root) {
  root.querySelectorAll('.ritem').forEach((el) => {
    const id = +el.dataset.schoolId;
    el.onmouseenter = () => setHover(id);
    el.onmouseleave = () => setHover(null);
    el.onclick = () => {
      if (S.expanded.has(id)) S.expanded.delete(id); else S.expanded.add(id);
      showSchool(id);
      renderRankList();
    };
    el.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); el.click(); }
    };
  });
}

function syncRowStates() {
  els.ranklist.querySelectorAll('.ritem').forEach((el) => {
    const id = +el.dataset.schoolId;
    el.classList.toggle('sel', id === S.selectedSchoolId);
    el.classList.toggle('hov', id === S.hoverSchoolId);
  });
}

/* 条件模式：已选学校 + 命中住宅 */
function renderCondList() {
  els.condBadge.textContent = S.sel.length;
  if (S.rightMode !== 'cond') return;
  if (!S.sel.length) {
    els.ranklist.innerHTML = '<div class="empty"><b>还没选学校</b><br>右侧点任意一所，或在左侧搜索 / 按区浏览里选，这里只显示已选学校与命中的小区</div>';
    return;
  }
  const hitCount = new Map();
  const nearest = new Map();
  S.residences.forEach((r) => (r.distances || []).forEach((dp) => {
    if (dp.school_id == null) return;
    hitCount.set(dp.school_id, (hitCount.get(dp.school_id) || 0) + 1);
    if (!nearest.has(dp.school_id) || dp.dist_m < nearest.get(dp.school_id)) nearest.set(dp.school_id, dp.dist_m);
  }));
  const schools = S.sel.map((id) => S.byId.get(id)).filter(Boolean)
    .sort((a, z) => (hitCount.get(z.id) || 0) - (hitCount.get(a.id) || 0)
      || (nearest.get(a.id) ?? 1e9) - (nearest.get(z.id) ?? 1e9));
  let html = `<div class="rank-sep">已选学校 · ${schools.length} 所</div>`;
  schools.forEach((s) => {
    html += `<div class="ritem ${s.id === S.selectedSchoolId ? 'sel' : ''}" data-school-id="${s.id}" tabindex="0" role="button">
      <span class="rk">${s.rank ?? ''}</span>
      <div class="rcol"><span class="nm">${escapeHtml(s.short_name || s.name)}</span>
      <span class="rmeta">${escapeHtml(s.district || '')} · 命中 ${hitCount.get(s.id) || 0}</span></div>
      ${levelBadge(s.level)}
    </div>`;
  });
  if (S.residences.length) {
    html += `<div class="rank-sep">命中住宅 · ${S.residences.length} 个</div>`;
    S.residences.slice(0, 60).forEach((h) => {
      const dp = (h.distances || [])[0];
      html += `<div class="ritem" data-res="${h.id}" tabindex="0" role="button">
        <span class="rk">住</span><div class="rcol"><span class="nm">${escapeHtml(h.name)}</span>
        <span class="rmeta">${dp ? dp.dist_m + ' 米' : ''}</span></div></div>`;
    });
  }
  els.ranklist.innerHTML = html;
  els.ranklist.querySelectorAll('[data-res]').forEach((el) => {
    el.onclick = () => openResidenceDetail(+el.dataset.res);
  });
  els.ranklist.querySelectorAll('.ritem[data-school-id]').forEach((el) => {
    el.onclick = () => showSchool(+el.dataset.schoolId);
  });
}

function renderRight() {
  els.rightSeg.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.mode === S.rightMode));
  if (S.rightMode === 'rank') {
    els.rankFilters.hidden = false;
    els.rankQ.closest('.rsearch').hidden = false;
    els.rightNote.textContent = '综合分 = 资料 40 + 榜单 25 + 覆盖 20 + 完整度 15；点条目看分数构成';
    renderRankList();
  } else {
    els.rankFilters.hidden = true;
    els.rankQ.closest('.rsearch').hidden = true;
    els.rightNote.textContent = S.sel.length ? `只显示已选 ${S.sel.length} 所学校与命中小区（几何测试，非入学结论）` : '从右侧名单或左侧搜索里选学校';
    renderCondList();
  }
}

/* ================= 左栏：搜索 / 选校器 ================= */
async function queryPicker(q) {
  const seq = ++S.picker.seq;
  try {
    const data = await api.schoolsRank(S.city?.name, { q, limit: 8 });
    if (seq !== S.picker.seq) return;
    S.picker.items = data.items || [];
  } catch (_) {
    if (seq !== S.picker.seq) return;
    S.picker.items = [];
  }
  S.picker.idx = S.picker.items.length ? 0 : -1;
  S.picker.open = true;
  renderPicker();
}

function renderPicker() {
  const { items, idx, open } = S.picker;
  if (!open || !items.length) { els.picker.hidden = true; return; }
  els.picker.innerHTML = items.map((s, i) => `
    <div class="prow ${i === idx ? 'on' : ''}" data-id="${s.id}">
      <span class="nm">${escapeHtml(s.short_name || s.name)}</span>
      <span class="rmeta">${escapeHtml(s.district || '')}</span>
      ${levelBadge(s.level)}
    </div>`).join('');
  els.picker.hidden = false;
  els.picker.querySelectorAll('.prow').forEach((el) => {
    el.onclick = () => pickSchool(+el.dataset.id);
  });
}
function closePicker() { S.picker.open = false; els.picker.hidden = true; }

function pickSchool(id) {
  closePicker();
  els.q.value = '';
  showSchool(id);
}

function addFromInput() {
  const v = els.q.value.trim();
  if (!v) { toast('先输入校名，如「伊河路」'); return; }
  if (S.picker.items.length) { pickSchool(S.picker.items[Math.max(0, S.picker.idx)].id); return; }
  queryPicker(v).then(() => {
    if (S.picker.items.length) pickSchool(S.picker.items[0].id);
    else toast(`没找到「${escapeHtml(v)}」，换个关键词试试（可省略“郑州市”）`);
  });
}

function paintChips() {
  if (!S.sel.length) {
    els.chips.innerHTML = '<div class="tip">还没选学校：右侧名单点一所，或上面搜校名</div>';
    return;
  }
  els.chips.innerHTML = S.sel.map((id) => {
    const s = S.byId.get(id) || {};
    return `<span class="chip-sel" data-school-id="${id}">
      ${levelBadge(s.level)}<span>${escapeHtml(s.short_name || s.name || id)}</span>
      <button data-x="${id}" aria-label="移除 ${escapeHtml(s.short_name || s.name || '')}">×</button>
    </span>`;
  }).join('');
  els.chips.querySelectorAll('[data-x]').forEach((b) => {
    b.onclick = () => {
      const id = +b.dataset.x;
      S.sel = S.sel.filter((x) => x !== id);
      removeShown(id);
      paintChips();
      renderRight();
      runSearch();
    };
  });
}

/* ================= 按区浏览 ================= */
function toggleDir(force) {
  S.dirOpen = force == null ? !S.dirOpen : !!force;
  els.dirPanel.hidden = !S.dirOpen;
  els.dirToggle.setAttribute('aria-expanded', String(S.dirOpen));
  if (S.dirOpen) renderDirList();
}

function dirFiltered() {
  const allow = { all: null, official: ['A', 'B'], estimate: ['C'], none: ['D'], pending: [null] }[S.dirFilter];
  return S.dirAll.filter((s) => {
    if (allow && !allow.includes(s.level)) return false;
    if (S.dirQ && !(s.name || '').includes(S.dirQ) && !(s.short_name || '').includes(S.dirQ)) return false;
    return true;
  });
}

function renderDirList() {
  const items = dirFiltered();
  const by = new Map();
  items.forEach((s) => {
    const d = s.district || '未分区';
    if (!by.has(d)) by.set(d, []);
    by.get(d).push(s);
  });
  if (!items.length) { els.dirList.innerHTML = '<div class="empty">没有匹配的学校</div>'; return; }
  let html = '';
  by.forEach((list, d) => {
    const open = S.dirOpenMap[d];
    html += `<div class="dirgroup">
      <button data-district="${escapeHtml(d)}" aria-expanded="${open ? 'true' : 'false'}">
        <b>${escapeHtml(d)}</b><span class="cnt">${list.length} 所</span><span class="caret">${open ? '▾' : '▸'}</span>
      </button>
      ${open ? list.map((s) => `<div class="diritem" data-id="${s.id}">
        <span class="nm">${escapeHtml(s.short_name || s.name)}</span>${levelBadge(s.level)}</div>`).join('') : ''}
    </div>`;
  });
  els.dirList.innerHTML = html;
  els.dirList.querySelectorAll('[data-district]').forEach((b) => {
    b.onclick = () => { S.dirOpenMap[b.dataset.district] = !S.dirOpenMap[b.dataset.district]; renderDirList(); };
  });
  els.dirList.querySelectorAll('.diritem').forEach((el) => {
    el.onclick = () => showSchool(+el.dataset.id);
  });
}

function paintCatalog() {
  const c = S.catalog;
  if (!c) return;
  const sum = (c.districts || []).map((d) => `${d.name} ${d.total}`).join(' · ');
  els.dirSummary.textContent = `${c.total} 所`;
  els.dirSummary.title = sum;
  els.cntAll.textContent = c.total;
  els.cntOfficial.textContent = (c.levels.A || 0) + (c.levels.B || 0);
  els.cntEstimate.textContent = c.levels.C || 0;
  els.cntNone.textContent = c.levels.D || 0;
  els.cntPending.textContent = c.none || 0;
}

/* ================= 检索 / 住宅 ================= */
function buildSearchPayload() {
  return {
    city_id: S.city?.id,
    levels: ['primary'],
    items: S.sel.map((id) => ({ school_id: id, radius_m: S.radius })),
    global_radius_m: S.radius,
    mode: 'any',
    has_clue: true,
    limit: 200,
  };
}

async function runSearch() {
  if (!S.city?.id) return;
  if (!S.sel.length) {
    S.residences = [];
    S.resHits = new Set();
    S.redResult.clear();
    paintResidences();
    renderHits();
    paintRedStats();
    return;
  }
  try {
    const data = await api.search(buildSearchPayload());
    S.residences = data.residences || [];
    S.resHits = new Set(S.residences.map((r) => r.id));
    paintResidences();
    renderHits();
    paintRedStats();
  } catch (e) {
    S.residences = [];
    S.resHits = new Set();
    toast('检索失败：' + escapeHtml(e.message));
    paintResidences();
    renderHits();
  }
}

async function loadAllResidences() {
  S.allResidences = [];
  if (!S.city?.id) return;
  try {
    S.allResidences = (await api.residencesAll(S.city.id)).residences || [];
  } catch (e) {
    if (!['NOT_FOUND', 'BLOCK_NOT_READY'].includes(e.code)) toast('住宅目录加载失败：' + escapeHtml(e.message));
  }
  paintResidences();
  paintRedStats();
}

function resClass(r) {
  if (!S.red) return null;
  const v = S.redResult.get(r.id)?.verdict;
  if (v === 'in') return { cls: 'mk-res', color: RES_COLOR };
  if (v === 'estimate') return { cls: 'mk-res cand', color: '#EA580C' };
  if (v === 'out') return { cls: 'mk-res fade', color: '#B91C1C' };
  return { cls: 'mk-res dim', color: '#94A3B8' };
}

let resMarkers = [];
function paintResidences() {
  if (map && resMarkers.length) map.remove(resMarkers);
  resMarkers = [];
  if (!map || !S.red) return;
  const AMap = window.AMap;
  S.allResidences.forEach((r) => {
    if (r.lng == null || r.lat == null) return;
    const c = resClass(r);
    if (!c) return;
    const el = document.createElement('div');
    el.className = c.cls;
    const mk = new AMap.Marker({ position: [r.lng, r.lat], anchor: 'center', content: el, zIndex: 14 });
    resMarkers.push(mk);
  });
  if (resMarkers.length) map.add(resMarkers);
}

function renderHits() {
  if (!S.sel.length) {
    els.hits.innerHTML = '<div class="empty">还没选学校<br>点右侧学校开始</div>';
    return;
  }
  if (!S.residences.length) {
    els.hits.innerHTML = `<div class="empty">半径 ${S.radius}m 内暂无可定位的已收录小区</div>`;
    return;
  }
  els.hits.innerHTML = S.residences.slice(0, 30).map((r) => {
    const dp = (r.distances || [])[0];
    const ex = (r.clues || []).some((c) => c.is_exception);
    return `<div class="hrow" data-res="${r.id}">
      <span class="nm">${escapeHtml(r.name)}</span>
      ${ex ? '<span class="tag w">楼号例外</span>' : ''}
      <span class="d">${dp ? dp.dist_m + 'm' : ''}</span></div>`;
  }).join('');
  els.hits.querySelectorAll('[data-res]').forEach((el) => {
    el.onclick = () => openResidenceDetail(+el.dataset.res);
  });
}

function paintRedStats() {
  let g = 0, est = 0, red = 0, pd = 0;
  S.allResidences.forEach((r) => {
    if (r.lng == null || r.lat == null) { pd += 1; return; }
    const v = S.redResult.get(r.id)?.verdict;
    if (v === 'in') g += 1;
    else if (v === 'estimate') est += 1;
    else if (v === 'out') red += 1;
  });
  S.missingCoords = pd;
  S.testCounts = { in: g, estimate: est, out: red, unknown: pd };
  els.countIn.textContent = g;
  els.countEstimate.textContent = est;
  els.countOut.textContent = red;
  els.countUnknown.textContent = pd;
  const total = S.allResidences.length;
  els.resNote.textContent = total ? `按 ${total} 个收录点位统计 · 几何测试，非入学结论` : '';
}

async function runRedTest() {
  S.redResult.clear();
  const pts = S.allResidences.filter((r) => r.lng != null && r.lat != null);
  const queue = pts.slice();
  const worker = async () => {
    while (queue.length) {
      const r = queue.shift();
      try {
        const d = await api.blocksAt({ lng: r.lng, lat: r.lat, school_ids: [], city_name: S.city?.name });
        S.redResult.set(r.id, { verdict: d.verdict });
      } catch (_) {
        S.redResult.set(r.id, { verdict: 'error' });
      }
    }
  };
  await Promise.all(Array.from({ length: 6 }, worker));
  paintResidences();
  paintRedStats();
}

/* ================= 详情卡 ================= */
function detailBanner(b, notice) {
  const lv = b.level || 'A';
  const radius = b.radius_m == null ? '—' : (b.radius_m >= 1000 ? (b.radius_m / 1000).toFixed(1) + 'km' : Math.round(b.radius_m) + 'm');
  els.bdBanner.hidden = false;
  els.bdBanner.className = 'bd-banner lv-' + (lv === 'A' ? 'a' : lv === 'B' ? 'b' : lv === 'C' ? 'c' : 'd');
  const units = b.units_located ?? b.units_total;
  if (lv === 'A') els.bdBanner.innerHTML = '<b>2026 公示四至 · 已核原文</b>';
  else if (lv === 'B') els.bdBanner.innerHTML = '<b>公示示意图描点 · 非电子边界</b>';
  else if (lv === 'C') els.bdBanner.innerHTML = `<b>估算范围：依据公示小区清单 ${units ?? '—'} 个，覆盖半径 ${radius}</b><small>估算范围，不是该校 2026 公示划片</small>`;
  else els.bdBanner.innerHTML = `<div><b>2026 公示未收录可围合的四至，圆圈为估算范围（半径 ${radius}）</b><small>按同区已围合学校等面积圆推算，非该校划片</small></div>`;
  if (notice && lv !== 'D') els.bdBanner.innerHTML += `<small>${escapeHtml(notice)}</small>`;
}

function aiActionsHtml(level) {
  let html = `<button class="btn btn-primary btn-sm" data-ai-school>AI 研判这所学校</button>`;
  if (level === 'C' || level === 'D' || level === null) {
    html += `<button class="btn btn-sm" data-ai-enrich>AI 联网查公示</button>`;
  }
  return html;
}

function renderDetailActions(level, schoolId) {
  els.bdActions.innerHTML = aiActionsHtml(level);
  const b1 = els.bdActions.querySelector('[data-ai-school]');
  if (b1) b1.onclick = () => openAiForSchool(schoolId);
  const b2 = els.bdActions.querySelector('[data-ai-enrich]');
  if (b2) b2.onclick = () => runEnrich(schoolId);
}

async function openDetail(block, schoolId) {
  let d = null;
  try { d = await api.blockDetail(block.school_id || schoolId); } catch (_) { d = null; }
  const school = (d && d.school) || S.byId.get(block.school_id || schoolId) || {};
  const b = Object.assign({}, block, (d && d.block) || {});
  els.bdTitle.textContent = school.name || b.school_name || '';
  els.bdSub.textContent = [school.district || b.district || '', `${b.year || 2026} 年` +
    (b.source_year && b.source_year !== b.year ? `（原公示 ${b.source_year}）` : '')].filter(Boolean).join(' · ');
  detailBanner(b, d && d.notice);
  renderDetailActions(b.level, block.school_id || schoolId);

  let html = '';
  if (b.area_km2 != null) html += `<div class="sec"><div class="kv"><b>面积</b>约 ${Number(b.area_km2).toFixed(2)} km²</div></div>`;
  const lv = b.level || 'A';
  html += `<div class="sec"><h3>${lv === 'C' || lv === 'D' ? '资料依据' : '公示四至原文'}<span>${lv === 'C' || lv === 'D' ? '估算说明，非公示原文' : '原样摘录'}</span></h3>
    <div class="rule-text">${escapeHtml(b.rule_text || '—')}</div></div>`;
  const meta = [b.source_title, b.source_publisher, b.source_publish_year].filter(Boolean).map(escapeHtml).join(' · ');
  if (b.source_raw_id || b.source_url || meta) {
    html += `<div class="sec"><h3>出处</h3><div class="clue">${meta ? `<div class="src-meta">${meta}</div>` : ''}`;
    if (b.source_raw_id) html += `<a class="source-link" href="/api/source/${b.source_raw_id}/raw" target="_blank" rel="noopener">查看公众号原文（本地存档）</a>`;
    else if (b.source_url) html += `<a class="source-link" href="${escapeHtml(b.source_url)}" target="_blank" rel="noopener">${escapeHtml(b.source_url)}</a>`;
    html += '</div></div>';
  } else {
    html += '<div class="sec"><h3>出处</h3><div class="clue"><span class="source-link none">未找到公示出处</span></div></div>';
  }
  if (b.note) html += `<div class="sec"><h3>备注</h3><div class="disc">${escapeHtml(b.note)}</div></div>`;
  if (lv === 'C' || lv === 'D') html += wechatHintHtml(school);
  html += '<div class="sec"><div class="disc">· 按 2026 公示资料几何化，非官方电子边界；几何测试，非入学结论。</div></div>';
  els.bdBody.innerHTML = html;
  els.blockDetail.hidden = false;
  bindCopyButtons();
}

async function openMissingDetail(schoolId) {
  const school = S.byId.get(schoolId) || S.dirAll.find((x) => x.id === schoolId) || {};
  els.bdTitle.textContent = school.name || school.short_name || '';
  els.bdSub.textContent = [school.district || '', '2026 年'].filter(Boolean).join(' · ');
  els.bdBanner.hidden = false;
  els.bdBanner.className = 'bd-banner lv-none';
  els.bdBanner.innerHTML = '<b>暂无 2026 公示划片资料（待核）</b><small>未绘制任何推测形状；该校仍在名单里，不会被静默丢弃</small>';
  renderDetailActions(null, schoolId);
  els.bdBody.innerHTML = wechatHintHtml(school) + '<div class="sec"><div class="disc">· 按 2026 公示资料几何化；几何测试，非入学结论。</div></div>';
  els.blockDetail.hidden = false;
  bindCopyButtons();
}

function closeDetail() {
  els.blockDetail.hidden = true;
  els.bdBanner.hidden = true;
  els.bdActions.innerHTML = '';
}

async function openResidenceDetail(rid) {
  let d;
  try { d = await api.residence(rid, S.city?.id, S.sel); } catch (e) { toast('详情加载失败：' + escapeHtml(e.message)); return; }
  els.bdTitle.textContent = d.name;
  els.bdSub.textContent = [d.district || '', d.address || ''].filter(Boolean).join(' · ');
  els.bdBanner.hidden = true;
  els.bdActions.innerHTML = '';
  let html = '<div class="sec"><h3>到已选学校的距离<span>直线距离，非步行</span></h3>';
  (d.distances || []).forEach((x) => {
    const inR = x.radius_m == null ? true : x.dist_m <= x.radius_m;
    html += `<div class="drow"><span class="nm">${escapeHtml(x.name || '')}</span>
      <span class="num">${x.dist_m}</span><span>米</span>
      <span class="ok ${inR ? '' : 'g'}">${inR ? '半径内' : '超出'}</span></div>`;
  });
  html += '</div>';
  html += '<div class="sec"><h3>学区线索<span>年份 + 出处</span></h3>';
  if (!(d.clues || []).length) html += '<div class="empty" style="padding:10px 0">该小区暂无可追溯的学区线索</div>';
  (d.clues || []).forEach((c) => {
    html += `<div class="clue"><div class="top"><b>${c.year || '—'} 年${c.clue_type === 'official' ? '划片' : c.clue_type === 'exception' ? '楼号例外' : '弱关联'}</b>
      <span class="tag ${c.confidence === 'low' ? 'w' : 'ok'}">${c.confidence === 'high' ? '可信度高' : c.confidence === 'medium' ? '中等' : '待核'}</span></div>
      <p>${escapeHtml(c.evidence || '')}</p></div>`;
  });
  html += '</div>';
  const disc = d.disclaimer || S.config?.disclaimer || {};
  html += `<div class="sec"><h3>必须知道</h3><div class="disc"><div>· ${escapeHtml(disc.catchment || '历史划片仅作参考，不构成入学承诺；请以入学当年公告为准。')}</div>
    <div>· ${escapeHtml(disc.residence || '点位为小区位置示意，不代表在售房源。')}</div></div></div>`;
  els.bdBody.innerHTML = html;
  els.blockDetail.hidden = false;
}

/* ---- 公众号补录提示（复制检索词） ---- */
function searchTermOf(school) {
  const n = school?.name || school?.short_name || '';
  const short = n.replace(/^郑州市/, '');
  return `${school?.district || ''} ${short} 2026 招生范围 划片`.replace(/\s+/g, ' ').trim();
}
function wechatHintHtml(school) {
  const term = searchTermOf(school);
  return `<div class="sec"><h3>资料可能只在公众号 / 校门口公示发布</h3>
    <div class="disc disc-warn">
      <div>本系统不自动抓公众号。复制检索词去微信搜原文，找到后交给补录脚本即可升级等级。</div>
      <div class="copyrow"><code class="term">${escapeHtml(term)}</code>
      <button class="copybtn" data-term="${escapeHtml(term)}">复制检索词</button></div>
    </div></div>`;
}
async function copyText(text) {
  try {
    if (navigator.clipboard) { await navigator.clipboard.writeText(text); return true; }
  } catch (_) { /* fall through */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch (_) { return false; }
}
function bindCopyButtons() {
  els.bdBody.querySelectorAll('.copybtn').forEach((btn) => {
    btn.onclick = async () => {
      const ok = await copyText(btn.dataset.term || '');
      btn.textContent = ok ? '已复制' : '复制失败';
      toast(ok ? '已复制检索词' : '复制失败，请手动选中复制');
      setTimeout(() => { btn.textContent = '复制检索词'; }, 1600);
    };
  });
}

/* ================= AI 研判 ================= */
const AI_MODE_LABEL = { school: '单校研判', point: '落点研判', enrich: '资料补全', general: '通用研判' };

function aiOpen() {
  S.ai.open = true;
  els.aiDock.hidden = false;
  document.body.classList.add('ai-open');
  requestAnimationFrame(() => els.aiDock.classList.add('show'));
  els.aiBtn.setAttribute('aria-expanded', 'true');
  setTimeout(() => { if (map && typeof map.resize === 'function') map.resize(); }, 240);
}
function aiClose() {
  S.ai.open = false;
  els.aiDock.classList.remove('show');
  document.body.classList.remove('ai-open');
  els.aiBtn.setAttribute('aria-expanded', 'false');
  setTimeout(() => {
    if (!S.ai.open) els.aiDock.hidden = true;
    if (map && typeof map.resize === 'function') map.resize();
  }, 240);
}

function aiReset(mode, inputText) {
  aiOpen();
  S.ai.mode = mode;
  S.ai.status = 'loading';
  els.aiMode.textContent = AI_MODE_LABEL[mode] || '通用';
  els.aiInput.textContent = inputText;
  els.aiNotice.hidden = true;
  els.aiError.hidden = true;
  els.aiSteps.innerHTML = '';
  els.aiSummary.textContent = '研判中…';
  els.aiConf.textContent = '';
  els.aiFindings.innerHTML = '';
  els.aiSources.innerHTML = '';
  els.aiGo.disabled = true;
  els.aiGo.textContent = '研判中…';
}
function aiDone() {
  els.aiGo.disabled = false;
  els.aiGo.textContent = '重新研判';
}

function aiFail(msg) {
  S.ai.status = 'error';
  els.aiSummary.textContent = '';
  els.aiError.hidden = false;
  els.aiErrorText.textContent = msg;
  els.aiGo.disabled = false;
  els.aiGo.textContent = '重新研判';
}

function degradedText(reason) {
  if (reason === 'LLM 未配置') return 'AI 模型未配置，已降级为本地规则研判（结论仍带出处）';
  if (reason === 'LLM 超时') return 'AI 模型超时，已降级为本地规则研判';
  if (reason === 'LLM 网络不可达') return '连不上 AI 模型服务（网络/代理问题），已降级为本地规则研判';
  if (reason === 'LLM 返回不合规') return 'AI 返回不合规，已降级为本地规则研判';
  return 'AI 暂不可用，已降级为本地规则研判';
}

async function renderAiResult(data) {
  const findings = data.findings || [];
  const steps = data.steps || [];
  S.ai.status = data.degraded ? 'degraded' : 'done';
  els.aiSteps.innerHTML = steps.map((st) => {
    const c = st.result_count != null ? ` · ${st.result_count} 条` : '';
    return `<div class="trace"><span>•</span><div><b>${escapeHtml(st.label || st.tool)}</b>${c}</div></div>`;
  }).join('') || '<div class="trace">— 无步骤记录</div>';
  els.aiSummary.textContent = data.summary || '（模型未给出结论）';
  const confs = findings.map((f) => f.confidence);
  const confTxt = confs.includes('high') ? '高' : confs.includes('medium') ? '中' : confs.length ? '待核' : '—';
  els.aiConf.textContent = `置信度：${confTxt} · 依据 ${findings.length} 条（每条都挂出处）`;
  els.aiFindings.innerHTML = findings.map((f) => {
    const refs = (f.evidence_source_ids || []).map((id) => `<button class="ref" data-src="${id}">来源 ${id}</button>`).join(' ');
    const conf = f.confidence === 'high' ? '可信度高' : f.confidence === 'medium' ? '中等' : '待核';
    const cls = f.confidence === 'high' ? 'ok' : f.confidence === 'medium' ? '' : 'w';
    return `<div class="finding"><p>${escapeHtml(f.claim)}</p>
      <div class="fmeta">${refs}<span class="tag ${cls}">${conf}</span></div></div>`;
  }).join('') || '<div class="disc">本次没有可挂出处的结论，参考结论本身。</div>';
  if (data.degraded) {
    els.aiNotice.hidden = false;
    els.aiNotice.textContent = data.note || degradedText(data.degraded_reason);
  }
  // 出处标题
  const ids = [...new Set(findings.flatMap((f) => f.evidence_source_ids || []))].slice(0, 20);
  if (ids.length) {
    try {
      const { sources } = await api.sourcesBatch(ids);
      els.aiSources.innerHTML = '<h4 style="margin:8px 0 4px;font-size:11px;color:#475569">出处明细</h4>' +
        (sources || []).map((s) => `<div>[来源 ${s.id}] ${escapeHtml(s.title || '')}${s.publisher ? ' · ' + escapeHtml(s.publisher) : ''}${s.publish_year ? ' · ' + s.publish_year : ''}</div>`).join('');
    } catch (_) { els.aiSources.innerHTML = ''; }
  }
  aiDone();
}

async function runJudge({ schoolIds, question, net, mode, inputText }) {
  aiReset(mode, inputText);
  try {
    const data = await api.aiJudge({
      city_id: S.city?.id, city_name: S.city?.name,
      school_ids: schoolIds || [], question: question || '', net, timeout_sec: 60,
    });
    await renderAiResult(data);
  } catch (e) {
    aiFail(`研判失败：${e.message}`);
  }
}

function openAiForSchool(schoolId) {
  const s = S.byId.get(schoolId) || {};
  const q = '2026 年这所学校招到哪（四至/小区清单）、我这种户口和房产能不能上、需要准备哪些材料？';
  runJudge({
    schoolIds: [schoolId], question: q, net: S.net, mode: 'school',
    inputText: `单校研判：${s.short_name || s.name || schoolId}｜问题：${q}`,
  });
}

async function judgePoint(lng, lat) {
  S.ai.point = [lng, lat];
  aiReset('point', `落点研判：${lng.toFixed(5)}, ${lat.toFixed(5)}（点击地图位置）`);
  let d;
  try {
    d = await api.blocksAt({ lng, lat, school_ids: S.sel, city_name: S.city?.name });
  } catch (e) {
    aiFail('落点研判失败：' + e.message);
    return;
  }
  const inside = d.inside || [];
  const names = inside.map((x) => x.school_name).filter(Boolean).join('、');
  const who = d.scope === 'selected' ? '已选学校的' : '全城已收录的';
  const verdictText = {
    in: `该点<b>在</b>${who}公示四至范围内${names ? '（' + names + '）' : ''}。绿 = 公示四至内，这只是几何测试，不等于录取。`,
    estimate: `该点<b>只在估算范围内</b>${names ? '（' + names + '）' : ''}。黄 = 估算内（小区清单圆/同区推算），不是确定在片。`,
    out: `该点<b>不在</b>${who}任何划片几何内（红）。邻近学校可能有详细规则未覆盖此处，请看具体学校原文。`,
    unknown: '该点附近缺坐标学校，无法判定（灰）。',
  }[d.verdict] || '无法判定。';
  els.aiSteps.innerHTML = `
    <div class="trace"><span>•</span><div><b>本地几何判定</b> · 命中 ${inside.length} 个块</div></div>
    <div class="trace"><span>•</span><div><b>四态输出</b> · ${escapeHtml(d.verdict)}（${d.scope === 'selected' ? '按已选学校' : '全城范围'}）</div></div>`;
  els.aiSummary.innerHTML = `${verdictText}<br><span style="color:#475569">判定口径：绿=公示四至内、黄=估算内、红=都不在、灰=缺坐标；不构成入学承诺。</span>`;
  const confMap = { in: '高（官方四至）', estimate: '低（估算范围）', out: '中（几何判定）', unknown: '无法判定' };
  els.aiConf.textContent = `置信度：${confMap[d.verdict] || '—'} · 依据 ${inside.length} 个几何块`;
  els.aiFindings.innerHTML = inside.length ? inside.map((x) => `<div class="finding"><p>${escapeHtml(x.school_name || '')}：${
    x.level === 'A' || x.level === 'B' ? '公示四至块' : '估算范围'}（${escapeHtml(x.level || '待核')}）</p>
    <div class="fmeta"><span class="tag ${x.level === 'A' ? 'ok' : 'w'}">${x.level === 'A' || x.level === 'B' ? '官方块' : '估算'}</span></div></div>`).join('')
    : '<div class="disc">该点不在任何已加载几何内；可在右侧点几所学校后再测。</div>';
  els.aiSources.innerHTML = inside.length ? '<h4 style="margin:8px 0 4px;font-size:11px;color:#475569">出处</h4><div>学校划片出处见对应学校的详情卡「出处」段（公示年份 + 文章名/公众号）。</div>' : '';
  S.ai.status = 'done';
  aiDone();
  if (map) {
    const AMap = window.AMap;
    const el = document.createElement('div');
    el.className = 'mk-point ' + (d.verdict === 'in' ? '' : d.verdict === 'estimate' ? 'cand' : d.verdict === 'out' ? 'fade' : 'dim');
    const mk = new AMap.Marker({ position: [lng, lat], anchor: 'center', content: el, zIndex: 30 });
    map.add(mk);
    S.ai.marker && map.remove(S.ai.marker);
    S.ai.marker = mk;
  }
}

async function runEnrich(schoolId) {
  const s = S.byId.get(schoolId) || {};
  aiReset('enrich', `资料补全：${s.short_name || s.name || schoolId}（联网查 2026 公示 → 生成待核候选块）`);
  try {
    const d = await api.enrich({ school_id: schoolId, city_name: S.city?.name, net: true });
    await renderAiResult(d.judge || {});
    const c = d.candidate;
    if (c && c.poly && c.poly.length >= 3 && window.AMap && map) {
      const poly = new window.AMap.Polygon({
        path: c.poly.map((p) => [p[0], p[1]]),
        fillColor: '#EA580C', fillOpacity: 0.12,
        strokeColor: '#EA580C', strokeWeight: 1.8, strokeStyle: 'dashed', zIndex: 25,
      });
      map.add(poly);
      overlays.push({ schoolId, poly, dot: null, label: null, labelEl: null, block: { level: 'C', poly: c.poly } });
      els.aiNotice.hidden = false;
      els.aiNotice.textContent = `已生成候选块：橙色虚线·待核（confidence=${c.confidence}），并写入待复核队列（候选 #${c.id}）。候选块不会自动变绿。`;
    } else {
      els.aiNotice.hidden = false;
      els.aiNotice.textContent = '联网未取得可落地的公示四至，未生成候选块（不写无出处形状）。';
    }
    if (d.queue_total != null) {
      els.aiSources.insertAdjacentHTML('beforeend',
        `<div style="margin-top:6px">待复核队列当前 ${d.queue_total} 条（candidate_block / pending）。</div>`);
    }
  } catch (e) {
    aiFail('补全研判失败：' + e.message);
  }
}

/* ================= 落点 / 红绿 ================= */
function onMapClick(e) {
  if (!e || !e.lnglat) return;
  const lng = e.lnglat.getLng();
  const lat = e.lnglat.getLat();
  if (lng == null || lat == null) return;
  S._mapClickAt = Date.now();
  judgePoint(lng, lat);
}

/** AMap 2.0 的 click 事件在某些容器/iframe 组合下不派发，这里补一层 DOM 兜底 */
function bindMapDomClick() {
  const el = $('map');
  if (!el || S._domClickBound) return;
  S._domClickBound = true;
  el.addEventListener('click', (ev) => {
    const t = ev.target;
    if (t && t.closest && t.closest(
      '.amap-marker,.amap-info,.amap-logo,.amap-copyright,.amap-controls,.amap-scalecontrol,.amap-toolbar,.amap-locate')) return;
    if (S._mapClickAt && Date.now() - S._mapClickAt < 500) return;   // 已由 AMap 事件处理
    if (!map || typeof map.containerToLngLat !== 'function') return;
    const rect = el.getBoundingClientRect();
    const px = ev.clientX - rect.left;
    const py = ev.clientY - rect.top;
    if (px < 0 || py < 0 || px > rect.width || py > rect.height) return;
    const ll = map.containerToLngLat(new window.AMap.Pixel(px, py));
    if (!ll) return;
    S._mapClickAt = Date.now();
    judgePoint(ll.getLng(), ll.getLat());
  });
}

/* ================= 图例 ================= */
const LEGEND_ITEMS = [
  { label: '四至（公示）', color: '#1D4ED8', style: 'solid' },
  { label: '清单估算', color: '#EA580C', style: 'dashed' },
  { label: '无资料', color: '#64748B', style: 'dashed' },
  { label: '住宅', color: '#15803D', style: 'dot' },
];
function renderLegend() {
  els.legend.innerHTML = LEGEND_ITEMS.map((it) => {
    const s = it.style === 'dot'
      ? `background:${it.color};border-radius:50%`
      : it.style === 'dashed'
        ? `border:1.5px dashed ${it.color};background:${hexToRgba(it.color, 0.14)}`
        : `border:2px solid ${it.color};background:${hexToRgba(it.color, 0.16)}`;
    return `<span><i style="${s}"></i>${escapeHtml(it.label)}</span>`;
  }).join('');
}

/* ================= 错误 / 状态 ================= */
function showError(msg, retry) {
  els.errText.textContent = msg;
  els.errBar.hidden = false;
  els.errRetry.onclick = () => { els.errBar.hidden = true; if (retry) retry(); };
}
function applyStatus() {
  const cfg = S.config || {};
  const set = (dot, txt, ready, label) => {
    dot.classList.toggle('on', !!ready);
    txt.textContent = ready ? `${label}就绪` : `${label}未就绪`;
  };
  set(els.dotMap, els.txtMap, cfg.map_ready, '地图');
  set(els.dotSearch, els.txtSearch, cfg.search_ready, '检索');
  set(els.dotAi, els.txtAi, cfg.ai_ready, 'AI');
}

/* ================= 城市 ================= */
function normalizeCities(data) {
  const one = (c) => ({
    name: c.name, adcode: c.adcode, center: c.center || [c.center_lng, c.center_lat],
    zoom: c.zoom, city_id: c.id ?? c.city_id, full_mode: c.full_mode,
    has_data: c.has_data ?? (c.full_mode === 1),
  });
  if (Array.isArray(data)) return { hot: [], cities: data.map(one) };
  if (data && Array.isArray(data.cities)) return { hot: data.hot || [], cities: data.cities.map(one) };
  if (data && data.name) return { hot: [], cities: [one(data)] };
  return { hot: [], cities: [] };
}
async function refreshCityPanel(kw = '') {
  let data = [];
  try { data = await api.cities(kw); } catch (e) { toast('城市列表加载失败：' + e.message); return; }
  const { hot, cities } = normalizeCities(data);
  S._cities = cities;
  els.hotBox.innerHTML = hot.map((n) => `<button data-city="${escapeHtml(n)}">${escapeHtml(n)}</button>`).join('');
  els.cityList.innerHTML = cities.length
    ? cities.map((c) => `<button data-city="${escapeHtml(c.name)}" class="${c.has_data ? 'has' : ''}">${escapeHtml(c.name)}</button>`).join('')
    : '<div style="color:#64748B;font-size:12px;padding:8px 0">没有匹配的城市</div>';
  els.cityPanel.querySelectorAll('[data-city]').forEach((el) => {
    el.onclick = () => {
      const entry = cities.find((x) => x.name === el.dataset.city);
      if (entry) setCity(entry);
    };
  });
}
function closeCityPanel() { els.cityPanel.hidden = true; els.cityBtn.setAttribute('aria-expanded', 'false'); }

async function loadCityData() {
  if (!S.city?.name) return;
  els.ranklist.innerHTML = '<div class="rskel"><i></i><i></i><i></i><i></i><i></i></div>';
  const [cat, dir, rank, ] = await Promise.all([
    api.catalog(S.city.name).catch(() => null),
    api.directory(S.city.name, { limit: 1000 }).catch(() => ({ items: [] })),
    api.schoolsRank(S.city.name, { limit: 1000 }).catch(() => ({ items: [], total: 0 })),
  ]);
  S.catalog = cat;
  S.dirAll = dir.items || [];
  S.allSchools = rank.items || [];
  S.byId.clear();
  S.allSchools.forEach((s) => S.byId.set(s.id, s));
  S.dirAll.forEach((s) => { if (!S.byId.has(s.id)) S.byId.set(s.id, s); });
  paintCatalog();
  renderRight();
  paintChips();
  await loadAllResidences();
}

async function setCity(entry) {
  S.city = {
    id: entry.city_id, name: entry.name, adcode: entry.adcode,
    center: entry.center, zoom: entry.zoom, full_mode: entry.full_mode,
  };
  els.cityName.textContent = entry.name;
  closeCityPanel();
  S.sel = [];
  S.expanded.clear();
  S.rightMode = 'rank';
  S.residences = [];
  S.allResidences = [];
  S.redResult.clear();
  S.rankQ = '';
  els.rankQ.value = '';
  S.dirOpenMap = {};
  clearShown();
  if (map && S.city.center) map.setZoomAndCenter(S.city.zoom || 12, S.city.center);
  await loadCityData();
  fitCity();
}

/* ================= 事件 ================= */
function bindEvents() {
  els.cityBtn.onclick = (e) => {
    e.stopPropagation();
    const show = els.cityPanel.hidden;
    els.cityPanel.hidden = !show;
    els.cityBtn.setAttribute('aria-expanded', String(show));
    if (show) { refreshCityPanel(); els.cityQ.focus(); }
  };
  document.addEventListener('click', (e) => {
    if (!els.cityPanel.hidden && !els.cityPanel.contains(e.target) && e.target !== els.cityBtn) closeCityPanel();
  });
  els.cityQ.addEventListener('input', debounce(() => refreshCityPanel(els.cityQ.value.trim()), 250));
  els.cityQ.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter') return;
    const v = els.cityQ.value.trim();
    const hit = (S._cities || []).find((c) => c.name === v);
    if (hit) setCity(hit);
  });

  els.addBtn.onclick = addFromInput;
  els.q.addEventListener('input', debounce(() => {
    if (!els.q.value.trim()) { closePicker(); } else { queryPicker(els.q.value.trim()); }
  }, 200));
  els.q.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); addFromInput(); return; }
    if (e.key === 'Escape') { closePicker(); return; }
    const n = S.picker.items.length;
    if (!n) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); S.picker.idx = (S.picker.idx + 1) % n; renderPicker(); }
    if (e.key === 'ArrowUp') { e.preventDefault(); S.picker.idx = (S.picker.idx - 1 + n) % n; renderPicker(); }
  });
  document.addEventListener('click', (e) => {
    if (S.picker.open && !els.searchbox.contains(e.target)) closePicker();
  });

  els.dirToggle.onclick = () => toggleDir();
  els.dirFilters.querySelectorAll('button').forEach((b) => {
    b.onclick = () => {
      S.dirFilter = b.dataset.f;
      els.dirFilters.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
      renderDirList();
    };
  });
  els.dirQ.addEventListener('input', debounce(() => { S.dirQ = els.dirQ.value.trim(); renderDirList(); }, 150));

  els.rightSeg.querySelectorAll('button').forEach((b) => {
    b.onclick = () => { S.rightMode = b.dataset.mode === 'cond' ? 'cond' : 'rank'; renderRight(); };
  });
  els.rankQ.addEventListener('input', debounce(() => { S.rankQ = els.rankQ.value; renderRankList(); }, 150));
  els.rankFilters.querySelectorAll('button').forEach((b) => {
    b.onclick = () => {
      S.rankFilter = b.dataset.lv;
      els.rankFilters.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
      renderRankList();
    };
  });
  els.ranklist.addEventListener('scroll', () => {
    if (S.rightMode !== 'rank') return;
    if (S._scrollRaf) return;
    S._scrollRaf = requestAnimationFrame(() => { S._scrollRaf = null; paintRankWindow(); });
  }, { passive: true });

  els.seg.querySelectorAll('button').forEach((b) => {
    b.onclick = () => {
      S.radius = +b.dataset.r;
      els.seg.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
      runSearch();
    };
  });

  document.querySelectorAll('.checks label').forEach((l) => {
    l.onclick = () => {
      if (l.dataset.lv === 'junior') toast('初中本轮不做（无官方公开边界）');
    };
  });

  els.btn2d.onclick = () => setMode('2d');
  els.btn3d.onclick = () => setMode('3d');
  els.btnCity.onclick = () => fitCity();
  els.btnClear.onclick = () => { clearShown(); toast('已清空地图展示（条件里的学校仍在）'); };
  els.btnRed.onclick = () => {
    S.red = !S.red;
    els.btnRed.classList.toggle('on', S.red);
    els.btnRed.setAttribute('aria-pressed', String(S.red));
    if (S.red) {
      toast('红绿测试：<b class="g">绿</b>=公示四至内，<b class="w">黄</b>=估算内，<b class="r">红</b>=都不在。几何测试，非入学结论。', 4200);
      runRedTest();
    } else {
      S.redResult.clear();
      paintResidences();
      paintRedStats();
    }
  };

  els.bdClose.onclick = closeDetail;
  els.aiBtn.onclick = () => {
    if (!S.ai.open) {
      aiOpen();
      const ids = S.selectedSchoolId ? [S.selectedSchoolId] : [];
      runJudge({
        schoolIds: ids,
        question: ids.length ? '这所学校附近有什么、我这套户口房产能不能上？' : '郑州小学入学需要哪些材料？',
        net: S.net, mode: 'general',
        inputText: ids.length ? `通用研判：已选 ${ids.length} 所学校` : '通用研判：未选学校，按本地库政策作答',
      });
    } else {
      aiClose();
    }
  };
  els.aiClose.onclick = aiClose;
  els.aiGo.onclick = () => {
    const ids = S.ai.mode === 'school' && S.selectedSchoolId ? [S.selectedSchoolId]
      : S.sel.length ? S.sel : (S.selectedSchoolId ? [S.selectedSchoolId] : []);
    if (S.ai.mode === 'point' && S.ai.point) { judgePoint(...S.ai.point); return; }
    if (S.ai.mode === 'enrich' && S.selectedSchoolId) { runEnrich(S.selectedSchoolId); return; }
    runJudge({ schoolIds: ids, question: '这所学校 2026 年招到哪、能不能上、需要哪些材料？', net: S.net, mode: S.ai.mode, inputText: els.aiInput.textContent });
  };
  els.aiRetry.onclick = () => els.aiGo.click();
  els.swNet.onclick = () => {
    S.net = !S.net;
    els.swNet.classList.toggle('on', S.net);
    els.swNet.setAttribute('aria-checked', String(S.net));
  };
  els.swNet.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); els.swNet.click(); } };

  els.rightToggle.onclick = () => els.rightPanel.classList.toggle('open');
  els.rightCollapse.onclick = () => {
    const collapsed = document.body.classList.toggle('right-collapsed');
    els.rightCollapse.setAttribute('aria-expanded', String(!collapsed));
    els.rightCollapse.textContent = collapsed ? '‹' : '›';
    setTimeout(() => { if (map && typeof map.resize === 'function') map.resize(); }, 120);
  };
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { closePicker(); aiClose(); } });
  window.addEventListener('resize', debounce(() => paintRankWindow(), 180));
}

/* ================= 启动 ================= */
async function boot() {
  bindEvents();
  renderLegend();
  try { S.config = await api.config(); } catch (_) { S.config = null; }
  applyStatus();
  els.footVersion.textContent = `v${S.config?.version || '—'} · ${S.config?.year || 2026} 口径`;
  els.footNote.textContent = '按 2026 公示资料几何化，非官方电子边界；无资料学校给估算圆并标注，不构成入学承诺';
  const def = S.config?.default_city;
  if (def) {
    S.city = { id: def.id, name: def.name, adcode: def.adcode, center: def.center, zoom: def.zoom, full_mode: def.full_mode };
    els.cityName.textContent = def.name;
  }
  await initMap();
  if (!S.city?.name) { els.ranklist.innerHTML = '<div class="empty">请先选择城市</div>'; return; }
  await loadCityData();
  fitCity();
  updateEmptyState();
  S.booted = true;
}
boot().catch((e) => { toast('页面初始化异常：' + (e && e.message ? e.message : e)); });
