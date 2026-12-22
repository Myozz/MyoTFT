import bundled from './data/tft-assets.json';

export interface GameAsset { id: string; name: string; icon: string; splash?: string; cost?: number; description?: string }
export interface UnlockRequirement {
  requiredPlayerLevel: number; requiresPostCombatUnlock: boolean; fieldInCombat: boolean;
  conditions: { name: string; description: string; requiredValue: number }[];
}
export interface AssetCatalog {
  version: string; locale: string; imageCount: number; downloadedAt: string;
  champions: Record<string, GameAsset>; traits: Record<string, GameAsset>;
  items: Record<string, GameAsset>; augments: Record<string, GameAsset>;
  unlocks: Record<string, UnlockRequirement>;
}
export const assetCatalog: AssetCatalog = bundled;
export function findAsset(id: string): GameAsset | undefined {
  return assetCatalog.champions[id] ?? assetCatalog.items[id] ?? assetCatalog.traits[id] ?? assetCatalog.augments[id];
}
export function assetUrl(path: string): string { return path.split('/').map(encodeURIComponent).join('/'); }
