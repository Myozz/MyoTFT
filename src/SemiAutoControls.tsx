import { useEffect, useState } from 'react';
import { invoke, isTauri } from '@tauri-apps/api/core';
import { assetCatalog } from './assets';

interface AssistTarget { unit_id: string; name: string; cost: number; quota: number }
interface AssistConfig { dry_run: boolean; auto_roll: boolean; max_rolls: number; max_spend: number; min_gold: number; targets: AssistTarget[] }
interface AssistStatus {
  config: AssistConfig; armed: boolean; running: boolean; rolls: number; spent: number;
  purchases: { unit_id: string; count: number }[]; message: string; error: string | null;
  calibration: { width: number; height: number; shop?: unknown | null; gold?: unknown | null; roll?: unknown | null } | null; calibrating: string | null;
}
const defaults: AssistConfig = { dry_run: true, auto_roll: false, max_rolls: 5, max_spend: 20, min_gold: 50, targets: [] };
const number = (value: string, min: number, max: number): number => Math.min(max, Math.max(min, Number.parseInt(value, 10) || min));

export default function SemiAutoControls({ pins = [], compact = false }: { pins?: { id: string; units: string[] }[]; compact?: boolean }): JSX.Element | null {
  const [status, setStatus] = useState<AssistStatus | null>(null);
  const [draft, setDraft] = useState<AssistConfig>(defaults);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [query, setQuery] = useState('');
  useEffect(() => {
    if (!isTauri()) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    let initial = true;
    async function poll(): Promise<void> {
      try {
        const next = await invoke<AssistStatus>('assist_status');
        if (!next?.config || !Array.isArray(next.config.targets)) throw new Error('Invalid assist status');
        if (active) { setStatus(next); if (initial) { setDraft(next.config); initial = false; } }
      } catch { if (active) setError('Không đọc được bộ điều khiển roll/mua. Mở bản desktop mới nhất.'); }
      if (active) timer = setTimeout(() => { void poll(); }, 750);
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, []);
  const update = (config: AssistConfig): void => { setDraft(config); setDirty(true); };
  async function action(action: string): Promise<void> {
    setBusy(true); setError('');
    try { await invoke('assist_action', { action }); setStatus(await invoke<AssistStatus>('assist_status')); }
    catch (reason) { setError(typeof reason === 'string' ? reason : 'Không thực hiện được thao tác.'); }
    finally { setBusy(false); }
  }
  async function save(): Promise<void> {
    setBusy(true); setError('');
    try { await invoke('assist_configure', { config: draft }); setStatus(await invoke<AssistStatus>('assist_status')); setDirty(false); }
    catch (reason) { setError(typeof reason === 'string' ? reason : 'Không lưu được thiết lập.'); }
    finally { setBusy(false); }
  }
  const add = (ids: string[]): void => {
    const selected = [...draft.targets];
    for (const id of new Set(ids)) {
      const champion = assetCatalog.champions[id];
      if (champion?.cost && !selected.some(t => t.unit_id === id)) selected.push({ unit_id: id, name: champion.name, cost: champion.cost, quota: 1 });
    }
    update({ ...draft, targets: selected.slice(0, 16) });
  };
  const calibrated = !!(status?.calibration?.shop && status.calibration.gold && status.calibration.roll);
  if (!isTauri()) return compact ? null : <p>Chức năng roll/mua chạy trong bản desktop Windows.</p>;
  if (compact) return status?.armed || status?.error ? <section className="assist-mini" aria-label="Trạng thái roll/mua">
    <small>{status.armed ? status.config.dry_run ? 'Quét thử' : 'Giữ F8' : 'Đã dừng'} · {status.rolls} roll · đã chi {status.spent} vàng</small>
    {status.armed && <button onClick={() => { void action('disarm'); }}>Dừng roll/mua</button>}{(error || status.error) && <small role="alert">{error || status.error}</small>}
  </section> : null;
  return <section className="assist-controls" aria-label="Roll và mua bán tự động">
    <div className="pin-heading"><h2>Roll & mua bán tự động</h2><span className="badge">{status?.armed ? 'Sẵn sàng · giữ F8' : 'Đang tắt'}</span></div>
    <fieldset disabled={busy || !!status?.armed}>
      <legend>1. Tướng cần mua</legend>
      <div className="actions">{pins.map((pin, i) => <button key={pin.id} onClick={() => add(pin.units)}>Dùng hướng ghim {i + 1}</button>)}</div>
      <label>Tìm tướng để thêm<input value={query} onChange={e => setQuery(e.target.value)} placeholder="Tên tướng" /></label>
      {query.trim() && <div className="actions">{Object.values(assetCatalog.champions).filter(c => c.name.toLocaleLowerCase('vi').includes(query.toLocaleLowerCase('vi')) && !draft.targets.some(t => t.unit_id === c.id)).slice(0, 8).map(c =>
        <button key={c.id} onClick={() => { add([c.id]); setQuery(''); }}>+ {c.name}</button>)}</div>}
      <div className="assist-targets">{draft.targets.map(t => <div key={t.unit_id}>
        <span>{t.name} <small>{t.cost} vàng</small></span>
        <label>Số bản {t.name}<input aria-label={`Số bản ${t.name}`} type="number" min={1} max={9} value={t.quota} onChange={e => update({ ...draft, targets: draft.targets.map(v => v.unit_id === t.unit_id ? { ...v, quota: number(e.target.value, 1, 9) } : v) })} /></label>
        <button aria-label={`Bỏ ${t.name}`} onClick={() => update({ ...draft, targets: draft.targets.filter(v => v.unit_id !== t.unit_id) })}>×</button>
      </div>)}</div>
    </fieldset>
    <fieldset disabled={busy || !!status?.armed}><legend>2. Giới hạn và chế độ</legend>
      <div className="assist-limits">
        <label>Vàng tối thiểu<input type="number" min={0} max={100} value={draft.min_gold} onChange={e => update({ ...draft, min_gold: number(e.target.value, 0, 100) })} /></label>
        <label>Chi tối đa mỗi lần bật<input type="number" min={1} max={100} value={draft.max_spend} onChange={e => update({ ...draft, max_spend: number(e.target.value, 1, 100) })} /></label>
        <label>Roll tối đa<input type="number" min={0} max={30} value={draft.max_rolls} onChange={e => update({ ...draft, max_rolls: number(e.target.value, 0, 30) })} /></label>
      </div>
      <label className="overlay-toggle"><input type="checkbox" checked={draft.auto_roll} onChange={e => update({ ...draft, auto_roll: e.target.checked })} />Roll khi shop không còn tướng cần mua</label>
      <label className="overlay-toggle"><input type="checkbox" checked={draft.dry_run} onChange={e => update({ ...draft, dry_run: e.target.checked })} />Quét thử, không click</label>
      <button disabled={!status || !dirty} onClick={() => { void save(); }}>Lưu thiết lập</button>{dirty && <small>Chưa lưu · lưu sẽ tắt chế độ đang bật.</small>}
    </fieldset>
    <fieldset disabled={busy || !!status?.armed}><legend>3. Đánh dấu vị trí trên TFT</legend>
      <p>Bấm một mục, chuyển sang TFT rồi đưa chuột tới từng góc và nhấn <kbd>F6</kbd>. Chọn dải tên 5 ô shop; vùng vàng chỉ chứa con số. Nút roll chỉ cần một điểm ở tâm nút.</p>
      <div className="actions"><button onClick={() => { void action('calibrate_shop'); }}>Đánh dấu vùng tên shop</button>
        <button onClick={() => { void action('calibrate_gold'); }}>Đánh dấu vùng vàng</button>
        <button onClick={() => { void action('calibrate_roll'); }}>Đánh dấu nút roll</button>
        <button onClick={() => { void action('clear_calibration'); }}>Xóa vị trí</button></div>
      <small>Đổi kích thước cửa sổ/độ phân giải TFT cần đánh dấu lại. Windows OCR phải có ngôn ngữ phù hợp.</small>
      <small>Shop {status?.calibration?.shop ? '✓' : '—'} · Vàng {status?.calibration?.gold ? '✓' : '—'} · Roll {status?.calibration?.roll ? '✓' : '—'}{status?.calibration ? ` · ${status.calibration.width}×${status.calibration.height}` : ''}</small>
    </fieldset>
    <div className="actions assist-run"><button disabled={busy || dirty || !!status?.armed || !calibrated || !draft.targets.length} onClick={() => { void action('arm'); }}>Sẵn sàng F8</button>
      <button disabled={busy} onClick={() => { void action('disarm'); }}>Dừng roll/mua</button></div>
    <p role="status">{status?.message ?? 'Đang khởi tạo…'}</p>
    {status?.calibrating && <p>Đang đánh dấu: {status.calibrating}</p>}
    <small>{status?.rolls ?? 0} roll · đã chi {status?.spent ?? 0} vàng · {status?.purchases?.reduce((n, p) => n + p.count, 0) ?? 0} lượt mua</small>
    {(error || status?.error) && <p role="alert" className="message">{error || status?.error}</p>}
  </section>;
}
