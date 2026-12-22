import { useState } from 'react';
import { findAsset, type GameAsset } from './assets';
import { UnitArt } from './GameAssets';
import type { MetaStats, MetaRow, Tier } from './serviceStats';
import { PinOverlayButton } from './Overlay';
import CompDetail from './CompDetail';
import { ActiveTraits } from './metaGuides';
import { Fragment } from 'react';

const pct = (n: number): string => new Intl.NumberFormat('vi-VN', { style: 'percent', minimumFractionDigits: 1 }).format(n);
const displayTier = (r: MetaRow): Tier => r.ranking?.combined_tier ?? r.tier;
const displayScore = (r: MetaRow): number => r.ranking?.combined_score ?? r.power_score ?? -r.adjusted_placement;
export default function MetaTable({ meta, onSelect }: { meta: MetaStats; onSelect: (asset: GameAsset) => void }): JSX.Element {
  const sets = [...new Set(meta.rows.map(row => row.set_number))].sort((a, b) => (b ?? 0) - (a ?? 0));
  const [set, setSet] = useState(String(sets[0] ?? ''));
  const [patch, setPatch] = useState('');
  const [tier, setTier] = useState<Tier | ''>('');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('tier');
  const [limit, setLimit] = useState(30);
  const [showSmall, setShowSmall] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const isV2 = meta.method.version === 'exact-board-v2';
  const patches = [...new Set(meta.rows.filter(r => String(r.set_number ?? '') === set).map(r => r.patch))];
  const rows = meta.rows.filter(r => String(r.set_number ?? '') === set && (!patch || r.patch === patch)
    && (showSmall || tier === 'U' || displayTier(r) !== 'U') && (!tier || displayTier(r) === tier)
    && r.units.some(id => `${findAsset(id)?.name ?? ''} ${id}`.toLowerCase().includes(query.toLowerCase())))
    .sort((a, b) => {
      if (sort === 'top4') return b.top4_rate - a.top4_rate || b.sample - a.sample;
      if (sort === 'avg') return a.average_placement - b.average_placement || b.sample - a.sample;
      if (sort === 'win') return b.win_rate - a.win_rate || b.sample - a.sample;
      if (sort === 'pick') return (b.pick_rate ?? 0) - (a.pick_rate ?? 0);
      return Number(displayTier(a) === 'U') - Number(displayTier(b) === 'U')
        || displayScore(b) - displayScore(a) || b.sample - a.sample;
    });
  return <section className="meta-section" aria-label="Tier list meta"><h3>Tier list meta</h3>
    <p>Trận xếp hạng trong 7 ngày · {meta.eligible_groups} nhóm đủ mẫu trên {meta.total_groups} nhóm đã quan sát. Mỗi hàng là một đội hình chính xác; biến thể được tách riêng.</p>
    <small>Tổng hợp lúc {new Date(meta.generated_at_ms).toLocaleString('vi-VN')}. {Date.now() - meta.generated_at_ms > 300000 ? 'Bản tổng hợp đã quá 5 phút; đang chờ server cập nhật.' : ''}</small>
    <div className="filters meta-filters"><label>Set meta<select value={set} onChange={e => { setSet(e.target.value); setPatch(''); }}>{sets.map(s => <option key={String(s)} value={String(s ?? '')}>{s ?? 'Chưa rõ set'}</option>)}</select></label>
      <label>Patch meta<select value={patch} onChange={e => setPatch(e.target.value)}><option value="">Tất cả (tách từng hàng)</option>{patches.map(p => <option key={p} value={p}>{/^\d+\.\d+$/.test(p) ? p : 'Chưa rõ patch'}</option>)}</select></label>
      <label>Tier<select value={tier} onChange={e => setTier(e.target.value as Tier | '')}><option value="">Tất cả tier</option>{['S', 'A', 'B', 'C', 'D', 'U'].map(t => <option key={t} value={t}>{t === 'U' ? 'Chưa đủ mẫu' : t}</option>)}</select></label>
      <label>Tìm tướng meta<input value={query} onChange={e => setQuery(e.target.value)} /></label></div>
    <div className="meta-toolbar"><label>Sắp xếp<select value={sort} onChange={e => setSort(e.target.value)}><option value="tier">Tier / Power Score</option><option value="top4">Top 4 cao nhất</option><option value="avg">Avg Place thấp nhất</option><option value="win">Win% cao nhất</option><option value="pick">Pick Rate cao nhất</option></select></label>
      <label className="overlay-toggle"><input type="checkbox" checked={showSmall} onChange={e => setShowSmall(e.target.checked)} />Hiện bài chưa đủ mẫu</label><span>{rows.length} đội hình khớp</span></div>
    <div className="data-table-scroll"><table className="data-table meta-table"><caption>{isV2 ? 'Power Score đa chỉ số · càng cao càng tốt' : 'Điểm hạng phiên bản cũ · càng thấp càng tốt'}</caption><thead><tr><th>Tier</th><th>Đội hình</th><th>Mẫu</th><th>Top 4</th><th>Hạng 1</th><th>Hạng TB</th><th>Pick Rate</th><th>Ổn định</th><th>Điểm</th><th aria-label="Thao tác đội hình"></th></tr></thead><tbody>
      {rows.slice(0, limit).map((r, index) => <Fragment key={`${JSON.stringify(r.units)}-${index}`}><tr><td><span className={`tier-badge tier-${displayTier(r)}`}>{displayTier(r) === 'U' ? 'Chưa đủ mẫu' : displayTier(r)}</span></td>
        <td><UnitArt ids={r.units} builds={r.build?.units} onSelect={onSelect} />

          <ActiveTraits units={r.units} set={r.set_number} /><small>{r.provisional ? 'Patch chưa rõ' : `Patch ${r.patch}`} · Set {r.set_number ?? '?'}</small></td>
        <td>{r.sample}<small>{r.matches} trận</small></td><td>{pct(r.top4_rate)}</td><td>{pct(r.win_rate)}</td><td>{r.average_placement.toFixed(2)}</td>
        <td>{r.pick_rate === undefined ? '—' : pct(r.pick_rate)}</td><td>{r.stability === 'consistent' ? 'Consistent' : r.stability === 'highroll' ? 'Highroll' : r.stability === 'balanced' ? 'Cân bằng' : '—'}</td>
        <td><strong>{r.ranking?.combined_score.toFixed(1) ?? r.power_score?.toFixed(1) ?? r.adjusted_placement.toFixed(2)}</strong>
          {r.ranking && <details><summary>Tổng hợp · {r.ranking.source_count} nguồn</summary><small>VN {r.ranking.local_score.toFixed(1)} · trọng số {pct(r.ranking.local_weight)}{r.ranking.provisional ? ' · tham khảo' : ''}</small>
            {r.ranking.sources.map(s => <small key={s.url}><a href={s.url} target="_blank" rel="noreferrer">{s.name}</a> · {s.tier} · {s.patch ?? 'chưa rõ patch'}</small>)}</details>}
          {r.score_breakdown && <details><summary>Chi tiết điểm VN</summary>
          <small>Avg: {r.score_breakdown.avg_quality?.toFixed(1)} · Top4: {r.score_breakdown.top4?.toFixed(1)} · Win: {r.score_breakdown.win?.toFixed(1)} · Ổn định: {r.score_breakdown.consistency?.toFixed(1)} · Pick: {r.score_breakdown.pick_rate?.toFixed(1)}</small></details>}</td><td className="comp-actions"><button className="comp-open" aria-expanded={expanded === JSON.stringify(r.units)} onClick={()=>setExpanded(expanded===JSON.stringify(r.units)?null:JSON.stringify(r.units))}>Chi tiết đội hình</button><PinOverlayButton units={r.units} build={r.build} /></td></tr>{expanded===JSON.stringify(r.units)&&<tr><td colSpan={10}><CompDetail units={r.units} build={r.build} variants={r.variants} set={r.set_number}/></td></tr>}</Fragment>)}
    </tbody></table></div>
    {rows.length > limit && <button onClick={() => setLimit(n => n + 30)}>Xem thêm 30 đội hình</button>}
    {!rows.length && <p>0 đội hình</p>}

  </section>;
}


