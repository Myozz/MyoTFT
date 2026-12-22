export const SERVICE_URL = 'https://tft.myo-manw.cloud';

export interface CompositionStats {
  patch: string; queue: number; set_number: number | null; units: string[];
  sample: number; matches: number; top4_rate: number; win_rate: number; average_placement: number;
}
export interface ServiceStats {
  match_count: number; board_count: number; pending_matches: number; quarantined_matches: number;
  last_ingested_at: string | null; collector: { state: string }; compositions: CompositionStats[];
  meta?: MetaStats;
}
export type Tier = 'S' | 'A' | 'B' | 'C' | 'D' | 'U';
export interface UnitBuild { unit_id: string; stars: number | null; items: string[] | null }
export interface ObservedBuild { basis: 'top4' | 'all'; sample: number; pool_sample: number; units: UnitBuild[];
  alternatives?: {unit_id:string;loadouts:{items:string[];stars:number|null;sample:number}[]}[] }
export interface ConsensusRanking {
  local_score: number; external_score: number | null; local_weight: number; source_count: number;
  combined_score: number; combined_tier: Tier; provisional: boolean;
  sources: { name: string; url: string; tier: string; score: number; patch: string | null }[];
}
export interface CompVariant {
  units: string[]; sample: number; matches: number; tier: Tier; power_score: number;
  replacements: { from_unit_id: string; to_unit_id: string }[];
}
export interface ChampionItemCombo { items: string[]; sample: number; matches: number; avg_placement: number; top4_rate: number; win_rate: number; patch: string | null; source_kind: string }
export interface ChampionStats {
  champion_id: string; name: string | null; cost: number | null; traits: string[] | null; set_number: number | null; patch: string | null; queue: number;
  stats: { sample: number; matches: number; avg_placement: number; top4_rate: number; win_rate: number; star_distribution: Record<string, number> | null };
  items_top3: ChampionItemCombo[]; source: string | null; provenance: Record<string, unknown>
}
export interface MetaRow extends CompositionStats {
  ranking?: ConsensusRanking;
  variants?: CompVariant[];
  tier: Tier; adjusted_placement: number; provisional: boolean;
  power_score?: number; pick_rate?: number; placement_stddev?: number;
  stability?: 'consistent' | 'highroll' | 'balanced';
  score_breakdown?: Record<string, number>;
  build?: ObservedBuild | null;
}
export interface MetaStats {
  generated_at_ms: number; since_ms: number; total_groups: number; eligible_groups: number;
  method: { version: string; minimum_boards: number; minimum_matches: number; window_days: number };
  rows: MetaRow[]; champion_stats?: ChampionStats[];
}
const object = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value);
const count = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
const between = (value: unknown, min: number, max: number): value is number => typeof value === 'number' && Number.isFinite(value) && value >= min && value <= max;

export function parseServiceStats(raw: unknown): ServiceStats {
  const invalid = (): never => { throw new Error('Dữ liệu máy chủ không đúng định dạng.'); };
  if (!object(raw) || !count(raw.match_count) || !count(raw.board_count) || !count(raw.pending_matches)
      || !count(raw.quarantined_matches) || !object(raw.collector) || typeof raw.collector.state !== 'string'
      || !(raw.last_ingested_at === null || typeof raw.last_ingested_at === 'string')
      || !Array.isArray(raw.compositions) || raw.compositions.length > 500) return invalid();
  const compositions = raw.compositions.map((row: unknown): CompositionStats => {
    if (!object(row) || typeof row.patch !== 'string' || !count(row.queue) || typeof row.comp !== 'string'
        || !count(row.sample) || row.sample < 1 || !count(row.matches) || row.matches < 1
        || !between(row.top4_rate, 0, 1) || !between(row.win_rate, 0, 1)
        || !between(row.average_placement, 1, 8) || !(row.set_number === null || count(row.set_number))) return invalid();
    const units: unknown = JSON.parse(row.comp);
    if (!Array.isArray(units) || !units.length || units.length > 40 || units.some(u => typeof u !== 'string' || u.length > 200)) return invalid();
    return { patch: row.patch, queue: row.queue, set_number: row.set_number, units: units as string[],
      sample: row.sample, matches: row.matches, top4_rate: row.top4_rate, win_rate: row.win_rate, average_placement: row.average_placement };
  });
  return { match_count: raw.match_count, board_count: raw.board_count, pending_matches: raw.pending_matches,
    quarantined_matches: raw.quarantined_matches, last_ingested_at: raw.last_ingested_at,
    collector: { state: raw.collector.state }, compositions,
    ...(raw.meta === undefined ? {} : { meta: parseMeta(raw.meta) }) };
}

export function parseMeta(raw: unknown): MetaStats {
  const invalid = (): never => { throw new Error('Dữ liệu xếp hạng không hợp lệ.'); };
  if (!object(raw) || !object(raw.method) || !['exact-board-v1', 'exact-board-v2'].includes(String(raw.method.version))
      || raw.method.minimum_boards !== 20 || raw.method.minimum_matches !== 10 || raw.method.window_days !== 7
      || !count(raw.generated_at_ms) || !count(raw.since_ms) || !count(raw.total_groups) || !count(raw.eligible_groups)
      || !Array.isArray(raw.rows) || raw.rows.length > 500) return invalid();
  const parsed = parseServiceStats({ match_count: 0, board_count: 0, pending_matches: 0, quarantined_matches: 0,
    last_ingested_at: null, collector: { state: 'ready' }, compositions: raw.rows });
  const rows = raw.rows.map((row: unknown, index): MetaRow => {
    if (!object(row) || !['S', 'A', 'B', 'C', 'D', 'U'].includes(String(row.tier))
        || !between(row.adjusted_placement, 1, 8) || typeof row.provisional !== 'boolean') return invalid();
    const comp = parsed.compositions[index]!;
    if (row.tier !== 'U' && (comp.sample < 20 || comp.matches < 10)) return invalid();
    const metrics: Partial<MetaRow> = {};
    if (raw.method && object(raw.method) && raw.method.version === 'exact-board-v2') {
      if (!between(row.power_score, 0, 100) || !between(row.pick_rate, 0, 1)
          || !between(row.placement_stddev, 0, 4) || !['consistent', 'highroll', 'balanced'].includes(String(row.stability))
          || !object(row.score_breakdown) || !['avg_quality','top4','win','consistency','pick_rate'].every(key => between((row.score_breakdown as Record<string, unknown>)[key], 0, 100))) return invalid();
      metrics.power_score = row.power_score; metrics.pick_rate = row.pick_rate;
      metrics.placement_stddev = row.placement_stddev; metrics.stability = row.stability as MetaRow['stability'];
      metrics.score_breakdown = row.score_breakdown as Record<string, number>;
    }
    return { ...comp, ...metrics, ...(row.ranking == null ? {} : { ranking: parseRanking(row.ranking) }), ...(row.variants == null ? {} : { variants: parseVariants(row.variants, comp.units) }), build: row.build == null ? null : parseBuild(row.build, comp.units),
      tier: row.tier as Tier, adjusted_placement: row.adjusted_placement, provisional: row.provisional };
  });
  return { method: { version: String(raw.method.version), minimum_boards: 20, minimum_matches: 10, window_days: 7 }, rows,
    ...(raw.champion_stats === undefined ? {} : { champion_stats: parseChampionStats(raw.champion_stats) }),
    generated_at_ms: raw.generated_at_ms, since_ms: raw.since_ms, total_groups: raw.total_groups, eligible_groups: raw.eligible_groups };
}

function parseChampionStats(raw: unknown): ChampionStats[] {
  const invalid = (): never => { throw new Error('Chỉ số tướng không hợp lệ.'); };
  if (!Array.isArray(raw) || raw.length > 500) return invalid();
  return raw.map((entry: unknown): ChampionStats => {
    if (!object(entry) || typeof entry.champion_id !== 'string' || entry.champion_id.length > 128
      || !(entry.name === null || typeof entry.name === 'string') || !(entry.cost === null || (count(entry.cost) && entry.cost <= 10))
      || !(entry.traits === null || (Array.isArray(entry.traits) && entry.traits.every(t => typeof t === 'string')))
      || !(entry.set_number === null || count(entry.set_number)) || !(entry.patch === null || typeof entry.patch === 'string') || !count(entry.queue)
      || !object(entry.stats) || !count(entry.stats.sample) || !count(entry.stats.matches) || entry.stats.matches > entry.stats.sample
      || !between(entry.stats.avg_placement, 1, 8) || !between(entry.stats.top4_rate, 0, 1) || !between(entry.stats.win_rate, 0, 1)
      || !(entry.stats.star_distribution === null || object(entry.stats.star_distribution)) || !Array.isArray(entry.items_top3) || entry.items_top3.length > 3
      || !(entry.source === null || typeof entry.source === 'string') || !object(entry.provenance)) return invalid();
    const combos = entry.items_top3.map((combo: unknown): ChampionItemCombo => {
      if (!object(combo) || !Array.isArray(combo.items) || combo.items.length !== 3 || combo.items.some(i => typeof i !== 'string')
        || !count(combo.sample) || !count(combo.matches) || combo.matches > combo.sample || !between(combo.avg_placement, 1, 8)
        || !between(combo.top4_rate, 0, 1) || !between(combo.win_rate, 0, 1) || !(combo.patch === null || typeof combo.patch === 'string') || typeof combo.source_kind !== 'string') return invalid();
      return { items: combo.items as string[], sample: combo.sample, matches: combo.matches, avg_placement: combo.avg_placement,
        top4_rate: combo.top4_rate, win_rate: combo.win_rate, patch: combo.patch as string | null, source_kind: combo.source_kind };
    });
    return { champion_id: entry.champion_id, name: entry.name as string | null, cost: entry.cost as number | null,
      traits: entry.traits as string[] | null, set_number: entry.set_number as number | null, patch: entry.patch as string | null,
      queue: entry.queue, stats: { sample: entry.stats.sample, matches: entry.stats.matches, avg_placement: entry.stats.avg_placement,
        top4_rate: entry.stats.top4_rate, win_rate: entry.stats.win_rate, star_distribution: entry.stats.star_distribution as Record<string, number> | null },
      items_top3: combos, source: entry.source as string | null, provenance: entry.provenance };
  });
}

function parseVariants(raw: unknown, canonical: string[]): CompVariant[] {
  const invalid = (): never => { throw new Error('Biến thể đội hình không hợp lệ.'); };
  if (!Array.isArray(raw) || raw.length > 8) return invalid();
  return raw.map((variant: unknown): CompVariant => {
    if (!object(variant) || !Array.isArray(variant.units) || variant.units.length < 1 || variant.units.length > 40
      || !variant.units.every(unit => typeof unit === 'string' && unit.length > 0 && unit.length <= 200)
      || !count(variant.sample) || variant.sample < 1 || !count(variant.matches) || variant.matches < 1
      || !between(variant.power_score, 0, 100) || !['S','A','B','C','D','U'].includes(String(variant.tier))
      || !Array.isArray(variant.replacements) || variant.replacements.length > 8) return invalid();
    const variantUnits = variant.units as string[];
    const replacements = variant.replacements.map((replacement: unknown) => {
      if (!object(replacement) || typeof replacement.from_unit_id !== 'string' || typeof replacement.to_unit_id !== 'string'
        || !canonical.includes(replacement.from_unit_id) || !variantUnits.includes(replacement.to_unit_id)) return invalid();
      return { from_unit_id: replacement.from_unit_id, to_unit_id: replacement.to_unit_id };
    });
    return { units: variantUnits, sample: variant.sample, matches: variant.matches,
      tier: variant.tier as Tier, power_score: variant.power_score, replacements };
  });
}

function parseRanking(raw: unknown): ConsensusRanking {
  const invalid = (): never => { throw new Error('Dữ liệu đồng thuận meta không hợp lệ.'); };
  if (!object(raw) || !between(raw.local_score, 0, 100) || !(raw.external_score === null || between(raw.external_score, 0, 100))
    || !between(raw.local_weight, 0, 1) || !count(raw.source_count) || raw.source_count > 20
    || !between(raw.combined_score, 0, 100) || !['S','A','B','C','D','U'].includes(String(raw.combined_tier))
    || typeof raw.provisional !== 'boolean' || !Array.isArray(raw.sources) || raw.sources.length !== raw.source_count) return invalid();
  const sources = raw.sources.map((s: unknown) => {
    if (!object(s) || typeof s.name !== 'string' || s.name.length > 100 || typeof s.url !== 'string' || s.url.length > 1000
      || !/^https:\/\//.test(s.url) || typeof s.tier !== 'string' || s.tier.length > 16 || !between(s.score, 0, 100)
      || !(s.patch === null || typeof s.patch === 'string')) return invalid();
    return { name: s.name, url: s.url, tier: s.tier, score: s.score, patch: s.patch as string | null };
  });
  return { local_score: raw.local_score, external_score: raw.external_score, local_weight: raw.local_weight,
    source_count: raw.source_count, combined_score: raw.combined_score, combined_tier: raw.combined_tier as Tier,
    provisional: raw.provisional, sources };
}

export function parseBuild(raw: unknown, ids: string[]): ObservedBuild {
  const invalid = (): never => { throw new Error('Mẫu sao/trang bị không hợp lệ.'); };
  if (!object(raw) || !['top4','all'].includes(String(raw.basis)) || !count(raw.sample) || raw.sample < 1
      || !count(raw.pool_sample) || raw.pool_sample < raw.sample || !Array.isArray(raw.units) || raw.units.length !== ids.length) return invalid();
  const units = raw.units.map((unit: unknown, index): UnitBuild => {
    if (!object(unit) || unit.unit_id !== ids[index] || !(unit.stars === null || (count(unit.stars) && unit.stars >= 1 && unit.stars <= 4))
        || !(unit.items === null || (Array.isArray(unit.items) && unit.items.length <= 3 && unit.items.every(item => typeof item === 'string' && item.length > 0 && item.length <= 128)))) return invalid();
    return { unit_id: String(unit.unit_id), stars: unit.stars, items: unit.items as string[] | null };
  });
  const alternatives: NonNullable<ObservedBuild['alternatives']> = [];
  if(raw.alternatives!==undefined){
    if(!Array.isArray(raw.alternatives)||raw.alternatives.length>ids.length)return invalid();
    for(const entry of raw.alternatives){
      if(!object(entry)||typeof entry.unit_id!=='string'||!ids.includes(entry.unit_id)||!Array.isArray(entry.loadouts)||entry.loadouts.length>5)return invalid();
      const loadouts=entry.loadouts.map((loadout:unknown)=>{
        if(!object(loadout)||!count(loadout.sample)||loadout.sample<1||!Array.isArray(loadout.items)||loadout.items.length>3||!loadout.items.every(id=>typeof id==='string'&&id.length<=128)||!(loadout.stars===null||between(loadout.stars,1,4)))return invalid();
        return {items:loadout.items as string[],stars:loadout.stars as number|null,sample:loadout.sample};
      });alternatives.push({unit_id:entry.unit_id,loadouts});
    }
  }
  return { basis: raw.basis as ObservedBuild['basis'], sample: raw.sample, pool_sample: raw.pool_sample, units, alternatives };
}

const PUBLIC_CACHE_KEY = 'myotft-public-stats-v1';
const MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024;
const MAX_CACHE_AGE_MS = 24 * 60 * 60 * 1000;
let lastSnapshot: { payload: string; saved_at: number; parsed: ServiceStats } | null = null;
const pendingRequests = new WeakMap<typeof fetch, Promise<ServiceStats>>();
export function serviceStatsError(reason: unknown): Error {
  if (reason instanceof DOMException && reason.name === 'AbortError') return new Error('Dữ liệu meta đang được cập nhật, hãy thử lại sau ít giây.');
  if (reason instanceof Error && /aborted without reason|aborted/i.test(reason.message)) return new Error('Dữ liệu meta đang được cập nhật, hãy thử lại sau ít giây.');
  return reason instanceof Error ? reason : new Error('Không tải được dữ liệu meta.');
}

export function getCachedServiceStats(): ServiceStats | null {
  try {
    const stored = localStorage.getItem(PUBLIC_CACHE_KEY);
    if (!stored || stored.length > MAX_SNAPSHOT_BYTES * 2) return null;
    const envelope: unknown = JSON.parse(stored);
    if (!object(envelope) || typeof envelope.saved_at !== 'number' || !Number.isFinite(envelope.saved_at)
      || Date.now() < envelope.saved_at || Date.now() - envelope.saved_at > MAX_CACHE_AGE_MS
      || typeof envelope.payload !== 'string' || new TextEncoder().encode(envelope.payload).byteLength > MAX_SNAPSHOT_BYTES) return null;
    if (lastSnapshot?.payload === envelope.payload && lastSnapshot.saved_at === envelope.saved_at) return lastSnapshot.parsed;
    const parsed = parseServiceStats(JSON.parse(envelope.payload));
    lastSnapshot = { payload: envelope.payload, saved_at: envelope.saved_at, parsed };
    return parsed;
  } catch { return null; }
}

export function loadServiceStats(fetcher: typeof fetch = fetch): Promise<ServiceStats> {
  const pending = pendingRequests.get(fetcher);
  if (pending) return pending;
  const request = fetchServiceStats(fetcher).finally(() => { pendingRequests.delete(fetcher); });
  pendingRequests.set(fetcher, request);
  return request;
}

async function fetchServiceStats(fetcher: typeof fetch): Promise<ServiceStats> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 45000);
  try {
    const response = await fetcher(`${SERVICE_URL}/v1/stats`, {
      headers: { Accept: 'application/json' }, signal: controller.signal, cache: 'no-store', redirect: 'error',
    });
    if (!response.ok) throw new Error(`Không lấy được dữ liệu (HTTP ${response.status}).`);
    const text = await response.text();
    if (new TextEncoder().encode(text).byteLength > MAX_SNAPSHOT_BYTES) throw new Error('Dữ liệu máy chủ vượt giới hạn.');
    const parsed = parseServiceStats(JSON.parse(text));
    const saved_at = Date.now();
    lastSnapshot = { payload: text, saved_at, parsed };
    try { localStorage.setItem(PUBLIC_CACHE_KEY, JSON.stringify({ saved_at, payload: text })); }
    catch { /* Storage limits/private mode must not prevent live data from loading. */ }
    return parsed;
  } finally { clearTimeout(timeout); }
}


