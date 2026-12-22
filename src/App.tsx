import { useState } from 'react';
import ServiceStatsPanel from './ServiceStatsPanel';
import { OverlayProvider, OverlayControls } from './Overlay';
import { AssetLibrary, AssetDetail } from './GameAssets';
import type { GameAsset } from './assets';

export default function App(): JSX.Element {
  const [page, setPage] = useState('Tier List');
  const [asset, setAsset] = useState<GameAsset | null>(null);
  return <OverlayProvider><div className="app"><aside className="sidebar">
    <a className="brand" href="#main">MyoTFT<span>Desktop companion</span></a>
    <nav aria-label="Điều hướng">{['Tier List', 'Tướng', 'Thư viện', 'Overlay', 'Thông tin'].map(name => <button key={name} aria-current={page === name ? 'page' : undefined} onClick={() => setPage(name)}>{name}</button>)}</nav>
  </aside><main id="main"><header className="app-header" data-tauri-drag-region><div className="app-header-title"><span className="eyebrow">MYOTFT / COMPANION</span><h1>{page}</h1></div><div className="app-header-status"><span className="status-dot" /><span className="app-live-label">LIVE META</span><span className="header-divider" />SET 19</div></header>
    {page === 'Tier List' && <ServiceStatsPanel />}
    {page === 'Tướng' && <ServiceStatsPanel view="champions" />}
    {page === 'Thư viện' && <><AssetLibrary onSelect={setAsset} />{asset && <AssetDetail asset={asset} onClose={() => setAsset(null)} />}</>}
    {page === 'Overlay' && <OverlayControls />}
    {page === 'Thông tin' && <section className="source"><h2>MyoTFT</h2><p>Build {__APP_BUILD_ID__}</p><p lang="en">MyoTFT isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.</p></section>}
  </main></div></OverlayProvider>;
}
