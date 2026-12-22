import { useState } from 'react';
import { assetUrl, findAsset } from './assets';
import type { ChampionStats } from './serviceStats';
import { AssetDetail } from './GameAssets';
import type { GameAsset } from './assets';

const pct = (value: number): string => `${(value * 100).toFixed(1)}%`;

export default function ChampionPanel({ champions }: { champions: ChampionStats[] }): JSX.Element {
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<GameAsset | null>(null);
  const filtered = champions.filter(champion => `${champion.name ?? ''} ${champion.champion_id}`.toLocaleLowerCase('vi').includes(query.toLocaleLowerCase('vi')));
  return <section className="champion-panel" aria-label="Tra cứu tướng">
    <div className="champion-panel-hero"><div><span className="eyebrow">CHAMPION LAB</span><h2>Chỉ số tướng</h2><p>Hiệu suất quan sát và ba bộ trang bị xuất hiện nhiều nhất trong cùng đội hình.</p></div><label>Tìm tướng<input value={query} onChange={event => setQuery(event.target.value)} placeholder="Jax, Ahri..." /></label></div>
    <div className="champion-list">{filtered.map(champion => <ChampionCard key={champion.champion_id} champion={champion} onSelect={setSelected} />)}</div>
    {!filtered.length && <p className="empty">Không có kết quả</p>}
    {selected && <AssetDetail asset={selected} onClose={() => setSelected(null)} />}
  </section>;
}

function ChampionCard({ champion, onSelect }: { champion: ChampionStats; onSelect: (asset: GameAsset) => void }): JSX.Element {
  const asset = findAsset(champion.champion_id);
  return <article className="champion-card"><div className="champion-card-head"><button className={`champion-card-portrait cost-${asset?.cost ?? champion.cost ?? 0}`} aria-label={champion.name ?? champion.champion_id} onClick={() => asset && onSelect(asset)}>{asset && <img src={assetUrl(asset.icon)} alt="" />}</button><div><h3>{champion.name ?? champion.champion_id}</h3><p>{champion.cost ? `${champion.cost} vàng` : 'Giá chưa có'} · {champion.stats.matches} trận độc lập</p><div className="champion-tags">{(champion.traits ?? []).slice(0, 3).map(trait => <span key={trait}>{findAsset(trait)?.name ?? trait}</span>)}</div></div></div>
    <div className="champion-metrics"><span aria-label={`Avg ${champion.stats.avg_placement.toFixed(2)}`}><strong>{champion.stats.avg_placement.toFixed(2)}</strong><small>Avg</small></span><span aria-label={`Top 4 ${pct(champion.stats.top4_rate)}`}><strong>{pct(champion.stats.top4_rate)}</strong><small>Top 4</small></span><span aria-label={`Win ${pct(champion.stats.win_rate)}`}><strong>{pct(champion.stats.win_rate)}</strong><small>Win</small></span><span aria-label={`Mẫu ${champion.stats.sample}`}><strong>{champion.stats.sample}</strong><small>Mẫu</small></span></div>
    <div className="champion-stars"><span className="card-kicker">SAO QUAN SÁT</span>{champion.stats.star_distribution ? Object.entries(champion.stats.star_distribution).sort().map(([star, count]) => <span key={star}>{star}★ <b>{count}</b></span>) : <small>Chưa đủ chi tiết sao</small>}</div>
    <div className="combo-title"><span className="card-kicker">TOP 3 TRANG BỊ</span><small>Chỉ bộ ba quan sát cùng tướng</small></div><div className="champion-combos">{champion.items_top3.map((combo, index) => <button key={`${combo.items.join('|')}-${index}`} className="combo-row" onClick={() => { const firstId = combo.items[0]; const first = firstId ? findAsset(firstId) : undefined; if (first) onSelect(first); }}><b>0{index + 1}</b><span className="combo-items">{combo.items.map(item => { const found = findAsset(item); return found ? <img key={item} src={assetUrl(found.icon)} alt={found.name} title={found.name} /> : <i key={item}>?</i>; })}</span><span className="combo-metric">{combo.avg_placement.toFixed(2)} Avg · {pct(combo.top4_rate)} Top4</span><span className="combo-source">{combo.source_kind === 'match_observation' ? 'Quan sát trận' : 'Nguồn meta'}</span></button>)}</div>
  </article>;
}
