import { useId, useState } from 'react';
import { assetUrl, findAsset, type GameAsset } from './assets';
import { AssetDetail, UnitArt } from './GameAssets';
import { ActiveTraits, guideSource, type MetaGuide } from './metaGuides';

export default function SourceGuide({ guide }: { guide: MetaGuide }): JSX.Element {
  const [phase, setPhase] = useState('late');
  const [asset, setAsset] = useState<GameAsset | null>(null);
  const id = useId();
  const units = phase === 'late' ? guide.late.map(u => u.unit_id) : phase === 'mid' ? guide.mid : guide.early.map(u => u.unit_id);
  const builds = phase === 'late' ? guide.late : phase === 'early' ? guide.early : undefined;
  return <section className="source-guide" aria-label="Guide từ nguồn meta">
    <h3>{guide.name} <small>{guide.playstyle}</small></h3>
    <small><a href={guide.source} target="_blank" rel="noreferrer">TFTAcademy · Set 19</a> · {new Date(guideSource.fetchedAt).toLocaleDateString('vi-VN')}
      {guide.positionSource && <> · <a href={guide.positionSource} target="_blank" rel="noreferrer">Vị trí TFTactics · {guideSource.patch}</a></>}</small>
    <div role="tablist" className="comp-phase-tabs" aria-label="Giai đoạn guide">{([['early', 'Đầu trận'], ['mid', 'Giữa trận'], ['late', 'Cuối trận']] as const).map(([value, name]) =>
      <button key={value} role="tab" id={`${id}-${value}`} aria-controls={`${id}-panel`} aria-selected={phase === value} onClick={() => setPhase(value)}>{name}</button>)}</div>
    <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${phase}`}>
      {units.length ? <><UnitArt ids={units} onSelect={setAsset} builds={builds?.map(u => ({ ...u, stars: u.stars ?? null }))} />
        <ActiveTraits units={units} /></>
        : null}
      {phase === 'late' && guide.positionSource && <div className="guide-hex-board" role="group" aria-label="Vị trí từ guide">{Array.from({ length: 4 }, (_, row) =>
        <div className="guide-hex-row" key={row}>{Array.from({ length: 7 }, (_, col) => {
          const unit = guide.late.find(u => u.cell === row * 7 + col);
          const asset = unit && findAsset(unit.unit_id);
          return <div key={col} className="guide-hex-cell" title={`Hàng ${row + 1}, ô ${col + 1}: ${asset?.name ?? 'Trống'}`}>{asset && <img src={assetUrl(asset.icon)} alt={asset.name} />}</div>;
        })}</div>)}</div>}
    </div>
    {guide.optional.length > 0 && <><h4>Tướng bổ sung theo nguồn</h4><UnitArt ids={guide.optional} onSelect={setAsset} /></>}
    <h4>Augment phù hợp theo tác giả</h4>
    {guide.augments.length ? <UnitArt ids={guide.augments} onSelect={setAsset} /> : null}
    {asset && <AssetDetail asset={asset} onClose={() => setAsset(null)} />}
  </section>;
}
