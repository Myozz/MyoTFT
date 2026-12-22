import { useState } from 'react';
import { assetCatalog, assetUrl, findAsset, type GameAsset } from './assets';
import type { UnitBuild } from './serviceStats';

function UnlockMark(): JSX.Element {
  return <span className="unlock-mark" role="img" aria-label="Cần Unlock" title="Tướng cần Unlock · chọn để xem điều kiện">
    <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M5 7V5a3 3 0 016 0v2M4 7h8v7H4z" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" /></svg>
  </span>;
}

export function UnitArt({ ids, onSelect, builds, recommended = false }: { ids: string[]; onSelect: (asset: GameAsset) => void; builds?: UnitBuild[]; recommended?: boolean }): JSX.Element {
  return <div className="unit-art">{ids.map((id, index) => {
    const asset = findAsset(id);
    const build = builds?.[index]?.unit_id === id ? builds[index] : undefined;
    return asset ? <div className="unit-card" key={`${id}-${index}`}>
      <button aria-label={asset.name} className={`unit-portrait cost-${asset.cost ?? 0}`} onClick={() => onSelect(asset)} title={`${asset.name}${asset.cost ? ` · ${asset.cost} vàng` : ''}${build?.stars ? ` · ${build.stars} sao` : ''}${assetCatalog.unlocks[id] ? ' · Cần Unlock' : ''}`}>
        <span className="portrait-frame">
          <img src={assetUrl(asset.icon)} width="46" height="46" loading="lazy" alt="" onError={e => { e.currentTarget.hidden = true; }} />
          {build && <span className="unit-stars" role="img" aria-label={build.stars ? `${build.stars} sao` : 'Sao chưa rõ'}>{build.stars ? '★'.repeat(build.stars) : '?'}</span>}
          {assetCatalog.unlocks[id] && <UnlockMark />}
        </span>
      </button>
      {build && <div className="unit-items" aria-label={`Trang bị của ${asset.name}`}>{(build.items ?? []).map((itemId, itemIndex) => {
        const item = findAsset(itemId);
        return item ? <button key={itemIndex} className="unit-item" aria-label={`${item.name} · ${asset.name}`} title={item.name} onClick={() => onSelect(item)}>
          <img src={assetUrl(item.icon)} width="20" height="20" loading="lazy" alt="" /></button> : <span key={itemIndex} className="item-unknown" title={itemId}>?</span>;
      })}</div>}
      <span className="unit-name">{asset.name}</span>
      {recommended && <span className="target-mark" aria-label={`Tướng mục tiêu: ${asset.name}`}>✓ Mục tiêu</span>}
    </div> : <span className="asset-unknown" key={`${id}-${index}`} title="Chưa có asset khớp ID">{id}</span>;
  })}</div>;
}

export function AssetDetail({ asset, onClose }: { asset: GameAsset; onClose: () => void }): JSX.Element {
  const unlock = assetCatalog.unlocks[asset.id];
  return <section className="asset-detail" aria-label="Chi tiết asset"><div className="pin-heading"><h3>{asset.name}</h3><button onClick={onClose}>Đóng chi tiết</button></div>
    <div className="asset-art"><img className={asset.splash ? 'asset-splash' : 'asset-icon-large'} src={assetUrl(asset.splash ?? asset.icon)} alt={asset.name} />{unlock && <UnlockMark />}</div>
    {asset.cost !== undefined && <p>{asset.cost} vàng</p>}
    {asset.description && <p>{asset.description.replace(/<[^>]*>/g, '')}</p>}
    {unlock && <section className="unlock-conditions"><h4>Điều kiện Unlock</h4>
      {unlock.requiredPlayerLevel > 0 && <p>Cấp người chơi tối thiểu: {unlock.requiredPlayerLevel}</p>}
      <ul>{unlock.conditions.map(condition => <li key={condition.name}>{condition.description.replace(/<[^>]*>/g, '')}</li>)}</ul>
      {unlock.requiresPostCombatUnlock && <p>Điều kiện được kiểm tra sau giao tranh.</p>}
    </section>}
    <small>{asset.id} · Riot Data Dragon {assetCatalog.version}</small>
  </section>;
}

export function AssetLibrary({ onSelect }: { onSelect: (asset: GameAsset) => void }): JSX.Element {
  const [category, setCategory] = useState<'champions' | 'items' | 'traits' | 'augments'>('champions');
  const [query, setQuery] = useState('');
  const [limit, setLimit] = useState(40);
  const records = Object.values(assetCatalog[category]).filter(a => `${a.name} ${a.id}`.toLocaleLowerCase('vi').includes(query.toLocaleLowerCase('vi')));
  return <details className="asset-library"><summary>Danh mục hình ảnh TFT · Data Dragon {assetCatalog.version}</summary>
    <div className="filters live-filters"><label>Loại asset<select value={category} onChange={e => { setCategory(e.target.value as typeof category); setLimit(40); }}>
      <option value="champions">Tướng</option><option value="items">Trang bị</option><option value="traits">Tộc / hệ</option><option value="augments">Augment</option></select></label>
      <label>Tìm asset<input value={query} onChange={e => { setQuery(e.target.value); setLimit(40); }} /></label></div>
    <p>{records.length} bản ghi · {assetCatalog.imageCount} ảnh đã tải. Chọn ảnh để xem chi tiết.</p>
    <UnitArt ids={records.slice(0, limit).map(a => a.id)} onSelect={onSelect} />
    {records.length > limit && <button onClick={() => setLimit(n => n + 40)}>Xem thêm asset</button>}
    {!records.length && <p>Không có asset khớp tìm kiếm.</p>}
  </details>;
}
