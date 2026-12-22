import snapshot from './data/meta-guides.json';
import { assetUrl, findAsset } from './assets';

export interface GuideUnit { unit_id: string; cell: number | null; stars: number | null; items: string[] }
export interface MetaGuide { name: string; playstyle: string; late: GuideUnit[]; mid: string[]; optional: string[];
  source: string; positionSource: string | null; midSource: string | null; early: GuideUnit[]; augments: string[];
  ratings?: {source: string; url: string; tier: string; score: number; patch: string | null}[] }
export interface GuideRank { compTier: 'S' | 'A' | 'B' | 'C' | 'D' | 'U'; compScore: number; augmentTier: string | null; sourceCount: number }
export const guideSource = snapshot;
const mapping = snapshot.championTraits as Record<string, string[]>;
const definitions = snapshot.traits as Record<string, { thresholds: number[] }>;

export function guidesForAugment(id: string): MetaGuide[] {
  return (snapshot.guides as MetaGuide[]).filter(g => g.augments.includes(id))
    .sort((a, b) => guideRank(b).compScore - guideRank(a).compScore || a.name.localeCompare(b.name));
}

export function guideRank(guide: MetaGuide): GuideRank {
  const scores = guide.ratings ?? [];
  const compScore = scores.length ? scores.reduce((total, rating) => total + rating.score, 0) / scores.length : 0;
  const tier = scores.map(rating => rating.tier).find(value => /^[SABCD]$/.test(value));
  return { compTier: (tier ?? 'U') as GuideRank['compTier'], compScore, augmentTier: null, sourceCount: scores.length };
}

export function activeTraits(units: string[], set: number | null = 19): { id: string; count: number; threshold: number }[] {
  if (set !== snapshot.set) return [];
  const counts = new Map<string, number>();
  for (const id of new Set(units)) for (const trait of mapping[id] ?? []) counts.set(trait, (counts.get(trait) ?? 0) + 1);
  return [...counts].flatMap(([id, count]) => {
    const threshold = definitions[id]?.thresholds.filter(n => n <= count).at(-1);
    return threshold ? [{ id, count, threshold }] : [];
  }).sort((a, b) => b.threshold - a.threshold || b.count - a.count || a.id.localeCompare(b.id));
}

export function matchGuide(units: string[], set: number | null = 19): MetaGuide | undefined {
  if (set !== snapshot.set) return undefined;
  const ids = new Set(units);
  // Require all authored core units; variants may add units, never silently omit a guide carry.
  return (snapshot.guides as MetaGuide[]).filter(g => g.late.length >= 5 && g.late.every(u => ids.has(u.unit_id))
    && g.late.length / ids.size >= .75).sort((a, b) => b.late.length - a.late.length)[0];
}

export function ActiveTraits({ units, set = 19 }: { units: string[]; set?: number | null }): JSX.Element {
  const traits = activeTraits(units, set);
  return <div className="active-traits" aria-label="Tộc hệ kích hoạt">
    {traits.map(t => { const asset = findAsset(t.id); return <span key={t.id} title={`${asset?.name ?? t.id}: ${t.count} tướng, mốc ${t.threshold}`}>
      {asset && <img src={assetUrl(asset.icon)} alt="" />}<b>{t.count}</b> {asset?.name ?? t.id}
    </span>; })}
  </div>;
}
