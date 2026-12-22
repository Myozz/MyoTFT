import type { ObservedBuild } from './serviceStats';
export interface ObservedLoadout { items: string[]; stars: number | null; sample: number }
export type BuildWithAlternatives = ObservedBuild & {
  alternatives?: { unit_id: string; loadouts: ObservedLoadout[] }[];
};

/** Inventory and loadouts are multisets: two copies require two completed items. */
export function canEquip(items: string[], inventory: string[]): boolean {
  if (!items.length) return false;
  const available = new Map<string, number>();
  inventory.forEach(id => available.set(id, (available.get(id) ?? 0) + 1));
  return items.every(id => {
    const count = available.get(id) ?? 0;
    if (!count) return false;
    available.set(id, count - 1);
    return true;
  });
}

export function observedOptions(id: string, build?: BuildWithAlternatives | null): ObservedLoadout[] {
  const representative = build?.units.find(u => u.unit_id === id);
  const options: ObservedLoadout[] = representative?.items?.length
    ? [{ items: [...representative.items], stars: representative.stars, sample: build!.sample }] : [];
  for (const option of build?.alternatives?.find(u => u.unit_id === id)?.loadouts ?? []) {
    if (!option.items.length || !Number.isSafeInteger(option.sample) || option.sample < 1) continue;
    const signature = [...option.items].sort().join('|');
    if (!options.some(o => o.stars === option.stars && [...o.items].sort().join('|') === signature)) options.push(option);
  }
  return options;
}

