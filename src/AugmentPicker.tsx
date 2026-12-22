import { useState } from 'react';
import { assetCatalog, findAsset } from './assets';
import { ActiveTraits, guideRank, guideSource, guidesForAugment, type MetaGuide } from './metaGuides';
import { UnitArt } from './GameAssets';

export default function AugmentPicker({ onPin, disabled = false }: { onPin: (guide: MetaGuide) => void; disabled?: boolean }): JSX.Element {
  const [augment, setAugment] = useState('');
  const choices = [...new Set(guideSource.guides.flatMap(g => g.augments))].sort((a, b) =>
    (findAsset(a)?.name ?? a).localeCompare(findAsset(b)?.name ?? b, 'vi'));
  const rows = augment ? guidesForAugment(augment).slice(0, 3) : [];
  return <section className="augment-picker" aria-label="Bài hợp augment">
    <header className="augment-picker-heading"><div><span className="eyebrow">LÕI ĐANG CÓ</span><h2>Chọn lõi để xem 3 hướng bài</h2></div></header>
    <label>Augment hiện tại<select aria-label="Tra cứu augment" value={augment} onChange={e => setAugment(e.target.value)}><option value="">Chọn lõi để xem bài tham khảo</option>
      {choices.map(id => <option key={id} value={id}>{assetCatalog.augments[id]?.name ?? id}</option>)}</select></label>
    {augment && <>
      <div className="augment-banners">{rows.map((g, index) => <AugmentBanner key={`${g.source}-${index}`} guide={g} index={index} onPin={onPin} disabled={disabled} />)}</div>
      </>}
  </section>;
}

function AugmentBanner({ guide, index, onPin, disabled }: { guide: MetaGuide; index: number; onPin: (guide: MetaGuide) => void; disabled: boolean }): JSX.Element {
  const rank = guideRank(guide);
  const units = guide.late.map(unit => unit.unit_id);
  return <article className={`augment-banner augment-banner-${rank.compTier}`} aria-label={`Gợi ý đội hình ${index + 1}: ${guide.name}`}>
    <div className="augment-banner-number">0{index + 1}</div>
    <div className="augment-banner-body">
      <div className="augment-banner-topline"><span className={`tier-badge tier-${rank.compTier}`}>Tier bài {rank.compTier}</span><span className="augment-tier-muted">Tier lõi —</span><span className="augment-score">{rank.compScore ? `${rank.compScore.toFixed(0)} điểm nguồn` : '—'}</span></div>
      <h3>{guide.name}</h3><p>{guide.playstyle} · {rank.sourceCount} nguồn đánh giá · <a href={guide.source} target="_blank" rel="noreferrer">Mở guide</a></p>
      <UnitArt ids={units} builds={guide.late} onSelect={() => {}} recommended />
      <ActiveTraits units={units} />
      <button className="augment-pin-action" disabled={disabled} onClick={() => onPin(guide)}>Ghim bài: {guide.name}</button>
    </div>
  </article>;
}
