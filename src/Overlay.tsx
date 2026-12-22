import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { invoke, isTauri } from '@tauri-apps/api/core';
import { UnitArt, AssetDetail } from './GameAssets';
import type { GameAsset } from './assets';
import type { ObservedBuild } from './serviceStats';
import CompDetail from './CompDetail';
import AugmentPicker from './AugmentPicker';
import type { MetaGuide } from './metaGuides';
import SemiAutoControls from './SemiAutoControls';
import BoardShopMatcher from './BoardShopMatcher';

interface Pin { id: string; units: string[]; build?: ObservedBuild | null }
interface OverlayStatus {
  phase: 'offline' | 'unknown' | 'lobby' | 'loading' | 'in_game';
  source: string; foreground: boolean; visible: boolean; preview: boolean;
  enabled: boolean; pins: Pin[]; error: string | null;
}
interface OverlayContextValue {
  status: OverlayStatus | null; error: string;
  action: (action: string) => Promise<void>;
  configure: (enabled: boolean, pins: Pin[]) => Promise<void>;
}
const Context = createContext<OverlayContextValue | null>(null);
export function AugmentReferences(): JSX.Element {
  const ctx = useContext(Context);
  const pin = (guide: MetaGuide): void => {
    if (!ctx?.status) return;
    const units = guide.late.map(u => u.unit_id);
    const id = pinId(units);
    const exists = ctx.status.pins.some(p => p.id === id);
    // At capacity, explicit selection replaces the second reference, preserving the first.
    const pins = exists ? ctx.status.pins : [...ctx.status.pins.slice(0, 1), { id, units }];
    void ctx.configure(ctx.status.enabled, pins);
  };
  return <><AugmentPicker onPin={pin} disabled={!ctx?.status} />{ctx?.status?.pins.length === 2 && <small>Chọn bài mới sẽ thay hướng ghim thứ hai.</small>}</>;
}
export function OverlayProvider({ children }: { children: ReactNode }): JSX.Element {
  const [status, setStatus] = useState<OverlayStatus | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!isTauri()) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const update = async (): Promise<void> => {
      try { const next = await invoke<OverlayStatus>('overlay_status'); if (active) setStatus(next); }
      catch { if (active) setError('Không đọc được trạng thái overlay.'); }
      if (active) timer = setTimeout(() => { void update(); }, 1000);
    };
    void update();
    return () => { active = false; clearTimeout(timer); };
  }, []);
  async function refresh(): Promise<void> { setStatus(await invoke<OverlayStatus>('overlay_status')); setError(''); }
  async function action(value: string): Promise<void> {
    try { await invoke('overlay_action', { action: value }); await refresh(); }
    catch { setError('Không thực hiện được thao tác overlay. Thử lại trong companion.'); }
  }
  async function configure(enabled: boolean, pins: Pin[]): Promise<void> {
    try { await invoke('overlay_configure', { settings: { enabled, pins } }); await refresh(); }
    catch { setError('Không lưu được overlay. Tối đa 2 hướng bài; hãy bỏ ghim một hướng trước.'); }
  }
  return <Context.Provider value={{ status, error, action, configure }}>{children}</Context.Provider>;
}

const phases: Record<OverlayStatus['phase'], string> = {
  offline: 'Chờ mở TFT', unknown: 'Đang xác định trạng thái TFT', lobby: 'TFT đang ở lobby',
  loading: 'TFT đang tải trận', in_game: 'TFT đang trong trận',
};
export function OverlayControls(): JSX.Element {
  const ctx = useContext(Context);
  if (!isTauri()) return <section className="overlay-controls"><strong>Overlay desktop</strong><p>Mở bản MyoTFT.exe để tự nhận diện TFT và hiện overlay.</p></section>;
  if (!ctx?.status) return <p role="status">Đang khởi tạo bộ nhận diện TFT…</p>;
  const { status, configure, action, error } = ctx;
  return <section className="overlay-controls overlay-shell" aria-label="Điều khiển overlay">
    <header className="overlay-control-header"><div><span className="eyebrow">DESKTOP COMPANION</span><h2>Overlay TFT</h2><p role="status">{phases[status.phase]}</p></div><span className={`overlay-status-pill overlay-status-${status.phase}`}><span className="status-dot" />{status.phase === 'in_game' ? 'ĐANG TRONG TRẬN' : 'ĐANG CHỜ'}</span></header>
    <div className="overlay-control-grid"><article className="overlay-control-card"><span className="card-kicker">TỰ ĐỘNG HIỂN THỊ</span><strong>{status.enabled ? 'Overlay đang bật' : 'Overlay đang tắt'}</strong><p>Hiện khi TFT vào loading/in-game và cửa sổ game đang ở trước.</p><label className="overlay-toggle"><input type="checkbox" checked={status.enabled} onChange={e => { void configure(e.target.checked, status.pins); }} />Tự hiện khi vào trận</label></article>
      <article className="overlay-control-card"><span className="card-kicker">THAM CHIẾU</span><strong>{status.pins.length}/2 hướng bài đã ghim</strong><p>Ghim từ Tier List để overlay giữ đúng tướng, sao và đồ quan sát.</p><div className="actions"><button onClick={() => { void action('preview'); }}>Xem thử overlay</button><button onClick={() => { void action('hide'); }}>Ẩn overlay</button></div></article></div>
    <section className="overlay-pins-card"><div className="pin-heading"><div><span className="card-kicker">HƯỚNG BÀI</span><strong>Danh sách đã ghim</strong></div><small>Tự ẩn khi Alt-Tab hoặc về lobby.</small></div>{status.pins.length ? status.pins.map((pin, index) => <div className="overlay-pin-row" key={pin.id}><span>0{index + 1}</span><span>{pin.units.length} tướng trong bài</span><button onClick={() => { void configure(status.enabled, status.pins.filter(p => p.id !== pin.id)); }}>Bỏ hướng bài {index + 1}</button></div>) : <p className="muted">Chưa có hướng bài. Ghim từ Tier List để bắt đầu.</p>}</section>
    {(error || status.error) && <p role="alert" className="message">{error || status.error}</p>}
    <details className="overlay-advanced"><summary>Hỗ trợ roll/mua (tùy chọn)</summary><SemiAutoControls pins={status.pins} /></details>
  </section>;
}

function pinId(units: string[]): string {
  let hash = 2166136261;
  for (const character of JSON.stringify(units)) { hash = Math.imul(hash ^ character.charCodeAt(0), 16777619); }
  return `units-${hash >>> 0}`;
}
export function PinOverlayButton({ units, build }: { units: string[]; build?: ObservedBuild | null }): JSX.Element | null {
  const ctx = useContext(Context);
  if (!ctx?.status) return null;
  const { status, configure } = ctx;
  const id = pinId(units);
  const pinned = status.pins.some(pin => pin.id === id);
  const needsBuild = pinned && !!build && !status.pins.find(pin => pin.id === id)?.build;
  return <button className="overlay-pin-button" aria-pressed={pinned} onClick={() => {
    void configure(status.enabled, needsBuild ? status.pins.map(pin => pin.id === id ? { id, units, build } : pin)
      : pinned ? status.pins.filter(pin => pin.id !== id) : [...status.pins, { id, units, build }]);
  }}>{needsBuild ? 'Cập nhật sao/đồ' : pinned ? 'Bỏ ghim overlay' : 'Ghim overlay'}</button>;
}

export default function OverlayPanel(): JSX.Element {
  return <OverlayProvider><OverlayContents /></OverlayProvider>;
}
function OverlayContents(): JSX.Element {
  const ctx = useContext(Context);
  const [asset, setAsset] = useState<GameAsset | null>(null);
  return <div className="tft-overlay">
    <header className="overlay-titlebar"><button className="overlay-drag" aria-label="Kéo overlay" onPointerDown={e => {
      if (e.button === 0) void ctx?.action('drag');
    }}>MyoTFT <span>{ctx?.status?.preview ? 'Xem thử' : 'Tham chiếu'}</span></button>
      <button aria-label="Mở companion" onClick={() => { void ctx?.action('companion'); }}>Mở app</button>
      <button aria-label="Ẩn overlay" onClick={() => { void ctx?.action('hide'); }}>×</button></header>
    <div className="overlay-reference">
      <SemiAutoControls compact />
      <AugmentReferences />
      <BoardShopMatcher onPin={guide => {
        const units = guide.late.map(unit => unit.unit_id); const id = pinId(units);
        void ctx?.configure(ctx.status?.enabled ?? true, [...(ctx.status?.pins ?? []).slice(0, 1), { id, units }]);
      }} />
      {ctx?.status?.pins.map((pin, index) => <section key={pin.id}><h2>Hướng bài {index + 1}</h2><UnitArt ids={pin.units} builds={pin.build?.units} onSelect={setAsset} recommended /><details><summary>Triển khai nhanh</summary><CompDetail units={pin.units} build={pin.build} compact/></details></section>)}
      {!ctx?.status?.pins.length && <p>Chưa ghim hướng bài. Mở companion và chọn “Ghim overlay” trên bài bạn muốn tham chiếu.</p>}
      {asset && <AssetDetail asset={asset} onClose={() => setAsset(null)} />}
      {ctx?.error && <p role="alert">{ctx.error}</p>}
      <footer>Nội dung đã ghim · OCR shop chỉ chạy khi bạn bật hỗ trợ và giữ F8.</footer>
    </div>
  </div>;
}
