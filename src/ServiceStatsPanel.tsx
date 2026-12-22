import { useEffect, useState } from 'react';
import { getCachedServiceStats, loadServiceStats, serviceStatsError, type ServiceStats } from './serviceStats';
import { type GameAsset } from './assets';
import { AssetDetail } from './GameAssets';
import MetaTable from './MetaTable';
import ChampionPanel from './ChampionPanel';
export default function ServiceStatsPanel({ view = 'meta' }: { view?: 'meta' | 'champions' }): JSX.Element {
 const [stats,setStats]=useState<ServiceStats|null>(getCachedServiceStats);
 const [cached,setCached]=useState(true);
 const [error,setError]=useState(''); const [busy,setBusy]=useState(false); const [refresh,setRefresh]=useState(0);
 const [asset,setAsset]=useState<GameAsset|null>(null);
 useEffect(()=>{let active=true;let timer:ReturnType<typeof setTimeout>;
 const update=async():Promise<void>=>{setBusy(true);try{const data=await loadServiceStats();if(active){setStats(data);setCached(false);setError('');}}catch(reason){if(active)setError(serviceStatsError(reason).message);}finally{if(active){setBusy(false);timer=setTimeout(()=>{void update();},30000);}}};
 void update();return()=>{active=false;clearTimeout(timer);};},[refresh]);
 return <section className="live-stats" aria-label="Dữ liệu TFT Việt Nam"><div className="meta-hero"><div><span className="eyebrow">RANKED SNAPSHOT · VIỆT NAM</span><h2>Meta đang thắng</h2><p>Đội hình được xếp theo Power Score, mẫu trận và độ ổn định.</p></div><button aria-label="Làm mới dữ liệu" className="refresh-button" disabled={busy} onClick={()=>setRefresh(v=>v+1)}><span className={busy?'refresh-spin':''}>↻</span> Làm mới</button></div><div className="meta-hero-stats"><span><strong>{stats?stats.match_count.toLocaleString('vi-VN'):'—'}</strong><small>trận</small></span><span><strong>{stats?stats.board_count.toLocaleString('vi-VN'):'—'}</strong><small>bàn đấu</small></span><span><strong>{stats?.meta?.eligible_groups ?? '—'}</strong><small>họ đủ mẫu</small></span></div><div className="pin-heading legacy-stats-line"><span>{stats?`${stats.match_count.toLocaleString('vi-VN')} trận`:'Đang đồng bộ meta'}</span>{stats&&<span>{stats.board_count.toLocaleString('vi-VN')} bàn đấu</span>}</div>
 {error&&<p role="alert">{error}{stats?' Đang giữ bản tải thành công gần nhất.':''}</p>}
 {stats&&cached&&<p className="cache-status" role="status">{new Date(stats.meta?.generated_at_ms ?? Date.now()).toLocaleTimeString('vi-VN')}</p>}
 {busy&&!stats&&<div className="meta-skeleton" role="status" aria-label="Đang tải dữ liệu"><span>Đang tải dữ liệu…</span>{[0,1,2].map(n=><div key={n}><span/><span/><span/></div>)}</div>}
 {stats?.meta&&view === 'meta'&&<MetaTable meta={stats.meta} onSelect={setAsset}/>} 
 {stats?.meta&&view === 'champions'&&<ChampionPanel champions={stats.meta.champion_stats ?? []}/>} 
 {asset&&<AssetDetail asset={asset} onClose={()=>setAsset(null)}/>}
 </section>;
}
