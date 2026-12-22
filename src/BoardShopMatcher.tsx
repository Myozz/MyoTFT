import { useMemo, useState } from 'react';
import { assetCatalog, findAsset } from './assets';
import { guideRank, guideSource, type MetaGuide } from './metaGuides';

export default function BoardShopMatcher({ onPin }: { onPin: (guide: MetaGuide) => void }): JSX.Element {
  const [board, setBoard] = useState<string[]>([]);
  const [shop, setShop] = useState<string[]>([]);
  const [query, setQuery] = useState('');
  const matches = useMemo(() => {
    const boardSet = new Set(board); const shopSet = new Set(shop);
    return (guideSource.guides as MetaGuide[]).map(guide => {
      const core = new Set(guide.late.map(unit => unit.unit_id));
      const boardHits = [...boardSet].filter(id => core.has(id)).length;
      const shopHits = [...shopSet].filter(id => core.has(id)).length;
      const fit = (boardHits * 70 + shopHits * 30) / Math.max(1, core.size);
      return { guide, score: fit + guideRank(guide).compScore / 20, boardHits, shopHits };
    }).filter(row => row.boardHits || row.shopHits).sort((a, b) => b.score - a.score).slice(0, 3);
  }, [board, shop]);
  const candidates = Object.values(assetCatalog.champions).filter(asset => asset.name.toLocaleLowerCase('vi').includes(query.toLocaleLowerCase('vi'))).slice(0, 8);
  const add = (bucket: 'board' | 'shop', id: string): void => { (bucket === 'board' ? setBoard : setShop)(values => values.includes(id) ? values : [...values, id]); setQuery(''); };
  const remove = (bucket: 'board' | 'shop', id: string): void => { (bucket === 'board' ? setBoard : setShop)(values => values.filter(value => value !== id)); };
  return <section className="board-shop-matcher" aria-label="Gợi ý theo bàn và shop"><header><div><span className="eyebrow">MATCHER</span><h2>Bàn & Shop</h2></div><span className="matcher-count">{matches.length} gợi ý</span></header>
    <div className="matcher-inputs"><label>Tướng đang có<input value={query} onChange={event => setQuery(event.target.value)} placeholder="Tìm tướng" /></label><div className="matcher-actions">{candidates.map(asset => <button key={asset.id} onClick={() => add('board', asset.id)}>Bàn + {asset.name}</button>)}</div></div>
    <div className="matcher-chips"><div><small>BÀN</small>{board.map(id => <button key={id} onClick={() => remove('board', id)}>{findAsset(id)?.name ?? id} ×</button>)}</div><div><small>SHOP</small>{shop.map(id => <button key={id} onClick={() => remove('shop', id)}>{findAsset(id)?.name ?? id} ×</button>)}</div></div>
    <div className="matcher-results">{matches.map((row, index) => <article key={row.guide.source} className="matcher-result"><span className="matcher-rank">0{index + 1}</span><div><strong>{row.guide.name}</strong><small>Tier {guideRank(row.guide).compTier} · {row.boardHits} bàn · {row.shopHits} shop</small></div><button onClick={() => onPin(row.guide)}>Ghim</button></article>)}</div>
  </section>;
}
