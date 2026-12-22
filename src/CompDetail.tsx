import SourceGuide from './SourceGuide';
import { matchGuide, ActiveTraits } from './metaGuides';
import { useState } from 'react';
import { assetCatalog, findAsset, type GameAsset } from './assets';
import { AssetDetail, UnitArt } from './GameAssets';
import type { CompVariant, ObservedBuild } from './serviceStats';
import { canEquip, observedOptions } from './strategy';

export interface CompDetailProps { units: string[]; build?: ObservedBuild | null; variants?: CompVariant[]; compact?: boolean; set?: number | null }

export default function CompDetail(props: CompDetailProps): JSX.Element {
  return <CompDetailContent key={JSON.stringify(props.units)} {...props} />;
}

function CompDetailContent({ units, build, variants = [], compact = false, set = 19 }: CompDetailProps): JSX.Element {
  const guide = matchGuide(units, set);
  const [asset, setAsset] = useState<GameAsset | null>(null);
  const [inventory, setInventory] = useState<string[]>([]);
  const [item, setItem] = useState('');
  const [chosen, setChosen] = useState<Record<string, number>>({});
  const itemChoices = Object.values(assetCatalog.items).sort((a, b) => a.name.localeCompare(b.name, 'vi'));
  const name = (id: string): string => findAsset(id)?.name ?? id;
  const candidates = [...new Set(units)].map(id => ({ id, options: observedOptions(id, build) })).filter(u => u.options.length);

  return <section className={`comp-detail${compact ? ' comp-detail-compact' : ''}`} aria-label="Chi tiết đội hình">
    <header><h3>Chi tiết đội hình</h3></header>
    <ActiveTraits units={units} set={set} />
    {variants.length > 0 && <section className="comp-variants" aria-label="Biến thể đội hình"><h4>Biến thể / optional</h4>
      {variants.map((variant, index) => <article key={`${variant.units.join('|')}-${index}`} className="comp-variant"><div><strong>{variant.tier} · {variant.sample} mẫu</strong><small>{variant.matches} trận · Power {variant.power_score.toFixed(1)}</small></div>
        <div className="comp-replacements">{variant.replacements.length ? variant.replacements.map(replacement => <span key={`${replacement.from_unit_id}-${replacement.to_unit_id}`}>{name(replacement.from_unit_id)} → {name(replacement.to_unit_id)}</span>) : <span>Biến thể tướng trong cùng họ bài</span>}</div>
        <UnitArt ids={variant.units} onSelect={setAsset} /></article>)}
    </section>}
    {guide && <SourceGuide guide={guide} />}
    <section className="comp-loadouts"><h4>Trang bị quan sát được</h4>
      <div className="comp-inventory"><label>Đồ hoàn chỉnh đang có<select value={item} onChange={e => setItem(e.target.value)}><option value="">Chọn trang bị</option>{itemChoices.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
        <button disabled={!item} onClick={() => setInventory(v => [...v, item])}>Thêm đồ</button>
        {inventory.map((id, i) => <button key={i} onClick={() => setInventory(v => v.filter((_, n) => n !== i))} aria-label={`Bỏ ${name(id)} số ${i + 1}`}>{name(id)} ×</button>)}
      </div>
      {candidates.map(({ id, options }) => <article key={id}><h5>{name(id)}</h5>{options.map((o, i) => <div className="comp-loadout" key={i}>
        <UnitArt ids={[id]} builds={[{ unit_id: id, items: o.items, stars: o.stars }]} onSelect={setAsset} />
        <small>{o.sample} mẫu · <span>{canEquip(o.items, inventory) ? 'Đủ đồ đang có' : 'Còn thiếu đồ'}</span></small>
        <button aria-pressed={chosen[id] === i} onClick={() => setChosen(v => ({ ...v, [id]: i }))}>{chosen[id] === i ? 'Đã chọn' : 'Chọn bộ đồ'} {i + 1}</button>
      </div>)}</article>)}
    </section>
    {asset && <AssetDetail asset={asset} onClose={() => setAsset(null)} />}
  </section>;
}
