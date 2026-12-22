/**
 * 后端接口封装（前端唯一出口）
 * 统一响应包：{ok:true,data,warnings,meta} 或 {ok:false,error:{code,message}}
 * 前端不持有任何 Key；JS Key/Secret 只由 /api/config 下发，仅用于底图脚本加载。
 */

const BASE = '/api';

export class ApiError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

async function unwrap(res) {
  let body;
  try {
    body = await res.json();
  } catch (_) {
    throw new ApiError('INTERNAL', '响应解析失败（后端返回非 JSON）');
  }
  if (body && body.ok === false) {
    const err = body.error || {};
    throw new ApiError(err.code || 'INTERNAL', err.message || '请求失败');
  }
  if (!res.ok) {
    throw new ApiError(res.status === 404 ? 'NOT_FOUND' : 'INTERNAL', `接口返回 ${res.status}`);
  }
  return body.data;
}

async function req(method, path, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) {
    opt.body = JSON.stringify(body);
    opt.headers['Content-Type'] = 'application/json;charset=utf-8';
  }
  let res;
  try {
    res = await fetch(BASE + path, opt);
  } catch (_) {
    throw new ApiError('NETWORK', '网络不通，无法连接后端服务');
  }
  return unwrap(res);
}

const qs = (params) =>
  Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
    .join('&');

export const api = {
  /** 前端启动首调：底图/检索/AI 就绪态、JS Key/Secret、默认城市、免责文案 */
  config: () => req('GET', '/config'),

  /** 城市下拉：?kw= 检索；返回兼容 {hot, cities} 与数组两种形态 */
  cities: (kw = '') => req('GET', '/cities' + (kw ? '?' + qs({ kw }) : '')),

  /** 榜单目录（无 list_key）或单榜明细（有 list_key） */
  ranking: (cityId, listKey) =>
    req('GET', '/ranking?' + qs({ city_id: cityId, list_key: listKey || undefined })),

  /** 学校输入提示兜底（v1.6 起返回 {items,total,...}，按综合分/校名排序，可过滤等级） */
  schools: (cityId, q, level, opts = {}) =>
    req('GET', '/schools?' + qs({
      city_id: cityId, city_name: opts.city_name, q, level,
      sort: opts.sort, limit: opts.limit, offset: opts.offset,
    })),

  /** 右栏全量名单：按综合分（rank_score）排序，含分数构成四行 */
  schoolsRank: (cityName, opts = {}) =>
    req('GET', '/schools?' + qs({
      city_name: cityName, sort: opts.sort || 'score', level: opts.level || 'all',
      q: opts.q, limit: opts.limit || 1000, offset: opts.offset || 0,
    })),

  /** 批量出处标题（AI findings 的 [来源 N] 用） */
  sourcesBatch: (ids) =>
    req('GET', '/sources?' + qs({ ids: (ids || []).join(',') })),

  /** v1.6 资料补全研判：AI 联网查公示 → 候选块（橙色虚线·待核）写入待复核队列 */
  enrich: (payload) =>
    new Promise((resolve, reject) => {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 100000);
      fetch(BASE + '/ai/enrich', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json;charset=utf-8' },
        body: JSON.stringify(payload),
        signal: ctl.signal,
      }).then(async (res) => {
        clearTimeout(timer);
        try {
          const body = await res.json();
          if (body && body.ok === false) {
            const err = body.error || {};
            throw new ApiError(err.code || 'INTERNAL', err.message || '补全研判失败');
          }
          if (!res.ok) throw new ApiError(res.status === 404 ? 'NOT_FOUND' : 'INTERNAL', `接口返回 ${res.status}`);
          resolve(body.data);
        } catch (e) { reject(e); }
      }).catch((e) => {
        clearTimeout(timer);
        if (e instanceof ApiError) reject(e);
        else if (e.name === 'AbortError')
          reject(new ApiError('TIMEOUT', '补全研判超时：模型或联网检索响应过慢，请稍后重试'));
        else reject(new ApiError('NETWORK', '网络不通，无法连接后端服务'));
      });
    }),

  /** 六区小学目录计数（按区浏览头行） */
  catalog: (cityName) => req('GET', '/catalog?' + qs({ city_name: cityName })),

  /** 选校器 / 按区浏览列表；level: all|official|estimate|none */
  directory: (cityName, opts = {}) =>
    req('GET', '/schools/directory?' + qs({
      city_name: cityName, district: opts.district, level: opts.level,
      q: opts.q, limit: opts.limit, offset: opts.offset,
    })),

  /** 右栏默认榜单：城市排名靠前的小学（小学族 ranking） */
  rankingSchools: (cityName, limit = 20, offset = 0) =>
    req('GET', '/ranking/schools?' + qs({ city_name: cityName, limit, offset })),

  /** 核心检索：多校条件 + 距离 + 线索过滤 */
  search: (payload) => req('POST', '/search', payload),

  /** 城市坐标解析（候选城市无 center 时兜底） */
  resolveCity: (name) => req('GET', '/cities/resolve?' + qs({ name })),

  /** 全城住宅目录（含缺坐标项，lng/lat 可能为 null） */
  residencesAll: (cityId) => req('GET', '/residences?' + qs({ city_id: cityId })),

  /** 住宅详情：逐校距离、线索、楼号例外、政策、免责 */
  residence: (id, cityId, schoolIds) =>
    req('GET', `/residences/${id}?` + qs({ city_id: cityId, school_ids: (schoolIds || []).join(',') })),

  /** 划片块：按城市 + 学段；无块时后端返回 BLOCK_NOT_READY */
  blocks: (cityName, schoolIds, level) =>
    req('GET', '/blocks?' + qs({ city_name: cityName, school_ids: (schoolIds && schoolIds.length) ? schoolIds.join(',') : undefined, level })),

  /** 单校划片详情（二开接口；404 时前端退回本地块记录） */
  blockDetail: (schoolId) => req('GET', `/blocks/${encodeURIComponent(schoolId)}`),

  /** 红绿落点测试：点是否落在已选学校（或全部）块内 */
  blocksAt: (payload) => req('POST', '/blocks/at', payload),

  /** AI 研判：可带联网开关、问题、住宅 id；客户端 100s 超时（≥90s），超时给可读提示 */
  aiJudge: (payload) =>
    new Promise((resolve, reject) => {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 100000);
      fetch(BASE + '/ai/judge', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json;charset=utf-8' },
        body: JSON.stringify(payload),
        signal: ctl.signal,
      }).then(async (res) => {
        clearTimeout(timer);
        try {
          const body = await res.json();
          if (body && body.ok === false) {
            const err = body.error || {};
            throw new ApiError(err.code || 'INTERNAL', err.message || '研判失败');
          }
          if (!res.ok) throw new ApiError(res.status === 404 ? 'NOT_FOUND' : 'INTERNAL', `接口返回 ${res.status}`);
          resolve(body.data);
        } catch (e) { reject(e); }
      }).catch((e) => {
        clearTimeout(timer);
        if (e instanceof ApiError) reject(e);
        else if (e.name === 'AbortError')
          reject(new ApiError('TIMEOUT', '研判超时：模型或联网检索响应过慢，请稍后重试'));
        else reject(new ApiError('NETWORK', '网络不通，无法连接后端服务'));
      });
    }),

  /** 区界（首屏背景；不画任何学校几何） */
  districts: (cityName) => req('GET', '/geo/districts?' + qs({ city_name: cityName })),

  /** 政策说明（展示用，不参与命中计算） */
  policy: (cityId, level) => req('GET', '/policy?' + qs({ city_id: cityId, level })),

  /** 出处详情 */
  source: (id) => req('GET', `/sources/${id}`),
};
