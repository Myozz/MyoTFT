use crate::detection::{GameRect, Lifecycle, Phase, ProcessSession};
use serde::{Deserialize, Serialize};
use std::{fs::File, io::{Read, Seek, SeekFrom}, path::{Path, PathBuf}, sync::Mutex};
use tauri::{Manager, PhysicalPosition, PhysicalSize};

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Pin {
    pub id: String,
    pub units: Vec<String>,
    #[serde(default)]
    pub build: Option<ObservedBuild>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct UnitBuild {
    pub unit_id: String,
    pub stars: Option<u8>,
    pub items: Option<Vec<String>>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ObservedBuild {
    pub basis: String,
    pub sample: u32,
    pub pool_sample: u32,
    pub units: Vec<UnitBuild>,
    #[serde(default)]
    pub alternatives: Vec<UnitAlternatives>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct UnitAlternatives { pub unit_id: String, pub loadouts: Vec<AlternativeLoadout> }
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AlternativeLoadout { pub items: Vec<String>, pub stars: Option<u8>, pub sample: u32 }

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Settings {
    pub enabled: bool,
    pub pins: Vec<Pin>,
}

impl Default for Settings {
    fn default() -> Self { Self { enabled: true, pins: Vec::new() } }
}

fn validate(settings: &Settings) -> Result<(), String> {
    if settings.pins.len() > 2 { return Err("Chỉ ghim tối đa 2 hướng bài".into()); }
    for pin in &settings.pins {
        if pin.id.is_empty() || pin.id.len() > 256 || pin.units.is_empty() || pin.units.len() > 16
            || pin.units.iter().any(|id| id.is_empty() || id.len() > 128 || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')) {
            return Err("Hướng bài không hợp lệ".into());
        }
        if let Some(build) = &pin.build {
            if !matches!(build.basis.as_str(), "top4" | "all") || build.sample == 0 || build.pool_sample < build.sample
                || build.units.len() != pin.units.len()
                || build.units.iter().zip(&pin.units).any(|(unit, id)| {
                    unit.unit_id != *id || unit.stars.is_some_and(|stars| !(1..=4).contains(&stars))
                    || unit.items.as_ref().is_some_and(|items| items.len() > 3 || items.iter().any(|item|
                        item.is_empty() || item.len() > 128 || !item.bytes().all(|b| b.is_ascii_alphanumeric() || b"_+-".contains(&b))))
                }) {
                return Err("Mẫu sao/trang bị không hợp lệ".into());
            }
            if build.alternatives.len()>pin.units.len() || build.alternatives.iter().any(|entry|
                !pin.units.contains(&entry.unit_id) || entry.loadouts.len()>5 || entry.loadouts.iter().any(|loadout|
                    loadout.sample==0 || loadout.items.len()>3 || loadout.stars.is_some_and(|s| !(1..=4).contains(&s)) ||
                    loadout.items.iter().any(|item| item.is_empty()||item.len()>128||!item.bytes().all(|b| b.is_ascii_alphanumeric()||b"_+-".contains(&b))))) {
                return Err("Trang bị thay thế không hợp lệ".into());
            }
        }
    }
    Ok(())
}

#[derive(Clone, Debug, Serialize)]
pub struct Status {
    pub phase: Phase,
    pub source: String,
    pub foreground: bool,
    pub visible: bool,
    pub preview: bool,
    pub enabled: bool,
    pub pins: Vec<Pin>,
    pub error: Option<String>,
}

pub struct Runtime {
    settings: Settings,
    path: PathBuf,
    status: Status,
    preview: bool,
    dismissed: bool,
}

impl Runtime {
    pub fn assist_context(&self) -> (Phase, Vec<String>) {
        (self.status.phase, self.settings.pins.iter().flat_map(|pin| pin.units.clone()).collect())
    }

    pub fn load(directory: &Path) -> Self {
        let path = directory.join("overlay-settings.json");
        // Two valid pins with five alternate loadouts per unit can exceed 16 KiB.
        let loaded = std::fs::read(&path).ok().filter(|b| b.len() <= 256 * 1024)
            .and_then(|bytes| serde_json::from_slice::<Settings>(&bytes).ok())
            .filter(|settings| validate(settings).is_ok());
        let settings = loaded.unwrap_or_default();
        Self { status: Status { phase: Phase::Offline, source: "tft_unreal_lifecycle".into(), foreground: false,
            visible: false, preview: false, enabled: settings.enabled, pins: settings.pins.clone(), error: None },
            settings, path, preview: false, dismissed: false }
    }

    fn save(&mut self, settings: Settings) -> Result<(), String> {
        validate(&settings)?;
        let directory = self.path.parent().ok_or("Không có thư mục cấu hình")?;
        std::fs::create_dir_all(directory).map_err(|_| "Không tạo được cấu hình overlay")?;
        let mut temporary = tempfile::NamedTempFile::new_in(directory).map_err(|_| "Không lưu được overlay")?;
        use std::io::Write;
        temporary.write_all(&serde_json::to_vec(&settings).map_err(|_| "Cấu hình overlay lỗi")?).map_err(|_| "Không lưu được overlay")?;
        temporary.as_file().sync_all().map_err(|_| "Không lưu được overlay")?;
        temporary.persist(&self.path).map_err(|_| "Không thay được cấu hình overlay")?;
        self.status.pins = settings.pins.clone();
        self.status.enabled = settings.enabled;
        self.settings = settings;
        Ok(())
    }
}

/// Replays at most the final 64 MiB at attachment, then only appended bytes.
#[derive(Default)]
pub struct Tail {
    session: Option<ProcessSession>,
    offset: u64,
    prefix: Vec<u8>,
    created: Option<std::time::SystemTime>,
    parser: Lifecycle,
}

impl Tail {
    pub fn read(&mut self, path: &Path, session: ProcessSession) -> Result<Phase, ()> {
        let mut file = File::open(path).map_err(|_| ())?;
        let meta = file.metadata().map_err(|_| ())?;
        let mut prefix = vec![0; meta.len().min(128) as usize];
        file.read_exact(&mut prefix).map_err(|_| ())?;
        let created = meta.created().ok();
        let reset = self.session.as_ref() != Some(&session) || meta.len() < self.offset || self.prefix != prefix || self.created != created;
        if reset {
            self.parser = Lifecycle::default();
            self.offset = meta.len().saturating_sub(64 * 1024 * 1024);
            self.session = Some(session.clone());
            self.prefix = prefix;
            self.created = created;
        }
        file.seek(SeekFrom::Start(self.offset)).map_err(|_| ())?;
        let mut chunk = [0_u8; 131072];
        let stop = meta.len();
        while self.offset < stop {
            let size = (stop - self.offset).min(chunk.len() as u64) as usize;
            let count = file.read(&mut chunk[..size]).map_err(|_| ())?;
            if count == 0 { break; }
            self.parser.feed(&chunk[..count], session.started);
            self.offset += count as u64;
        }
        Ok(self.parser.phase)
    }
}

pub fn should_show(enabled: bool, phase: Phase, foreground: bool, dismissed: bool, preview: bool) -> bool {
    preview || (enabled && matches!(phase, Phase::Loading | Phase::InGame) && foreground && !dismissed)
}

#[tauri::command]
pub fn overlay_status(state: tauri::State<'_, Mutex<Runtime>>) -> Result<Status, String> {
    Ok(state.lock().map_err(|_| "Overlay đang bận")?.status.clone())
}

#[tauri::command]
pub fn overlay_configure(window: tauri::WebviewWindow, state: tauri::State<'_, Mutex<Runtime>>, settings: Settings) -> Result<(), String> {
    if window.label() != "main" { return Err("Chỉ cấu hình trong companion".into()); }
    let mut runtime = state.lock().map_err(|_| "Overlay đang bận")?;
    runtime.save(settings)?;
    runtime.dismissed = false;
    if !runtime.settings.enabled { runtime.preview = false; }
    Ok(())
}

#[tauri::command]
pub fn overlay_action(window: tauri::WebviewWindow, state: tauri::State<'_, Mutex<Runtime>>, action: String) -> Result<(), String> {
    match action.as_str() {
        "preview" if window.label() == "main" => {
            let mut runtime = state.lock().map_err(|_| "Overlay đang bận")?;
            runtime.preview = true;
            runtime.dismissed = false;
        }
        "hide" => {
            let mut runtime = state.lock().map_err(|_| "Overlay đang bận")?;
            runtime.preview = false;
            runtime.dismissed = true;
        }
        "drag" if window.label() == "overlay" => { window.start_dragging().map_err(|_| "Không kéo được overlay")?; }
        "companion" => {
            if let Some(main) = window.app_handle().get_webview_window("main") {
                main.show().map_err(|_| "Không mở được companion")?;
                main.unminimize().map_err(|_| "Không mở được companion")?;
                main.set_focus().map_err(|_| "Không chuyển được companion")?;
            }
        }
        _ => return Err("Thao tác overlay không hợp lệ".into()),
    }
    Ok(())
}

pub fn start(app: &tauri::AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        let mut tail = Tail::default();
        let log = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).map(|root| root.join("TFT/Saved/Logs/TFT.log"));
        let mut last_rect: Option<GameRect> = None;
        loop {
            #[cfg(windows)]
            let process = crate::detection::windows::process();
            #[cfg(not(windows))]
            let process: Result<Option<ProcessSession>, ()> = Err(());
            let (phase, rect, error) = match process {
                Ok(Some(session)) => {
                    #[cfg(windows)]
                    let rect = crate::detection::windows::foreground(session.pid);
                    #[cfg(not(windows))]
                    let rect = None;
                    match log.as_ref().and_then(|path| tail.read(path, session).ok()) {
                        Some(phase) => (phase, rect, None),
                        None => { tail = Tail::default(); (Phase::Unknown, rect, Some("Không đọc được log vòng đời TFT".into())) },
                    }
                }
                Ok(None) => { tail = Tail::default(); (Phase::Offline, None, None) },
                Err(()) => { tail = Tail::default(); (Phase::Unknown, None, Some("Không xác định được tiến trình TFT".into())) },
            };
            if let Some(window) = app.get_webview_window("overlay") {
                // Release the state lock before dispatching native window operations.
                // A synchronous IPC command can otherwise block the UI thread on this mutex.
                let decision = if let Ok(mut runtime) = app.state::<Mutex<Runtime>>().lock() {
                    runtime.status.error = error;
                    if matches!(phase, Phase::Lobby | Phase::Offline) { runtime.dismissed = false; }
                    let show = should_show(runtime.settings.enabled, phase, rect.is_some(), runtime.dismissed, runtime.preview);
                    let previous_visible = runtime.status.visible;
                    runtime.status.phase = phase;
                    runtime.status.foreground = rect.is_some();
                    runtime.status.preview = runtime.preview;
                    Some((show, previous_visible))
                } else { None };
                if let Some((show, previous_visible)) = decision {
                    let mut window_error = false;
                    if show {
                        if let Some(ref rect) = rect {
                            if last_rect.as_ref() != Some(rect) || !previous_visible {
                                let scale = window.scale_factor().unwrap_or(1.0);
                                let width = (360.0 * scale).min(f64::from(rect.width - 24)) as u32;
                                let height = (420.0 * scale).min(f64::from(rect.height - 24)) as u32;
                                let _ = window.set_size(PhysicalSize::new(width, height));
                                let _ = window.set_position(PhysicalPosition::new(rect.x + rect.width - width as i32 - 12, rect.y + 12));
                            }
                        }
                        if !previous_visible {
                            let _ = window.set_focusable(false);
                            window_error = window.show().is_err();
                        }
                    } else if previous_visible { window_error = window.hide().is_err(); }
                    let visible = window.is_visible().unwrap_or(false);
                    if let Ok(mut runtime) = app.state::<Mutex<Runtime>>().lock() {
                        runtime.status.visible = visible;
                        if window_error { runtime.status.error = Some("Không thay đổi được cửa sổ overlay".into()); }
                    }
                }
            }
            last_rect = rect;
            std::thread::sleep(std::time::Duration::from_millis(750));
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lobby_alt_tab_and_dismiss_cannot_show_automatically() {
        for phase in [Phase::Lobby, Phase::Unknown, Phase::Offline] { assert!(!should_show(true, phase, true, false, false)); }
        assert!(should_show(true, Phase::Loading, true, false, false));
        assert!(!should_show(true, Phase::InGame, false, false, false));
        assert!(!should_show(true, Phase::InGame, true, true, false));
        assert!(!should_show(false, Phase::InGame, true, false, false));
        assert!(should_show(false, Phase::Offline, false, false, true));
    }

    #[test]
    fn pins_are_bounded_and_survive_restart() {
        let dir = tempfile::tempdir().unwrap();
        let mut runtime = Runtime::load(dir.path());
        let pin = Pin { id: "test".into(), units: vec!["DA_19_Ahri".into()], build: None };
        runtime.save(Settings { enabled: false, pins: vec![pin.clone()] }).unwrap();
        let loaded = Runtime::load(dir.path());
        assert!(!loaded.settings.enabled);
        assert_eq!(loaded.settings.pins[0].units[0], "DA_19_Ahri");
        assert!(runtime.save(Settings { enabled: true, pins: vec![pin.clone(),pin.clone(),pin] }).is_err());
    }

    #[test]
    fn pin_build_roundtrips_stars_items_and_rejects_wrong_unit_identity() {
        let raw = serde_json::json!({"enabled":true,"pins":[{"id":"a","units":["DA_Ashe19"],
            "build":{"basis":"top4","sample":2,"pool_sample":10,
                "units":[{"unit_id":"DA_Ashe19","stars":3,"items":["DA_AdaptiveHelm"]}]}}]});
        let settings: Settings = serde_json::from_value(raw).unwrap();
        assert_eq!(settings.pins[0].build.as_ref().unwrap().units[0].stars, Some(3));
        let dir = tempfile::tempdir().unwrap();
        let mut runtime = Runtime::load(dir.path());
        runtime.save(settings.clone()).unwrap();
        assert_eq!(Runtime::load(dir.path()).settings.pins[0].build.as_ref().unwrap().units[0].items.as_ref().unwrap()[0], "DA_AdaptiveHelm");
        let mut bad = settings;
        bad.pins[0].build.as_mut().unwrap().units[0].unit_id = "DA_Other".into();
        assert!(validate(&bad).is_err());
    }

    #[test]
    fn two_full_pins_with_alternatives_survive_restart() {
        let units: Vec<String> = (0..16).map(|index| format!("DA_Unit_{index}")).collect();
        let items = vec![format!("DA_{}", "A".repeat(97)); 3];
        let build = ObservedBuild {
            basis: "top4".into(), sample: 2, pool_sample: 20,
            units: units.iter().map(|id| UnitBuild {
                unit_id: id.clone(), stars: Some(2), items: Some(items.clone()),
            }).collect(),
            alternatives: units.iter().map(|id| UnitAlternatives {
                unit_id: id.clone(),
                loadouts: (0..5).map(|_| AlternativeLoadout {
                    items: items.clone(), stars: Some(3), sample: 2,
                }).collect(),
            }).collect(),
        };
        let settings = Settings { enabled: true, pins: (0..2).map(|index| Pin {
            id: format!("comp_{index}"), units: units.clone(), build: Some(build.clone()),
        }).collect() };
        assert!(serde_json::to_vec(&settings).unwrap().len() > 16 * 1024);
        let dir = tempfile::tempdir().unwrap();
        Runtime::load(dir.path()).save(settings.clone()).unwrap();
        let loaded = Runtime::load(dir.path());
        assert_eq!(serde_json::to_value(&loaded.settings).unwrap(), serde_json::to_value(settings).unwrap());
    }

    #[test]
    fn log_truncation_rotation_and_reused_pid_reset_old_phase() {
        let dir = tempfile::tempdir().unwrap(); let path = dir.path().join("TFT.log");
        let mut tail = Tail::default();
        let session = ProcessSession { pid: 1, started: 20261217000000000 };
        std::fs::write(&path, "[2026.12.17-05.00.00:123]LogLoad: LoadMap: host?game=/Set_19/Modes/BP_Mode_Standard\n").unwrap();
        assert_eq!(tail.read(&path, session.clone()), Ok(Phase::Loading));
        assert_eq!(tail.read(&path, session.clone()), Ok(Phase::Loading));
        assert_eq!(tail.read(&path, ProcessSession { pid: 1, started: 20261218000000000 }), Ok(Phase::Unknown));
        std::fs::write(&path, "[2026.12.17-05.01.00:123]LogLoad: LoadMap: /Mode_Bootstrap/Bootstrap\n").unwrap();
        assert_eq!(tail.read(&path, session), Ok(Phase::Lobby));
    }

    #[test]
    fn optional_real_log_replay_reports_only_lifecycle_counts() {
        if std::env::var("MYOTFT_VERIFY_LOCAL_LOG").as_deref() != Ok("1") { return; }
        let path = PathBuf::from(std::env::var_os("LOCALAPPDATA").unwrap()).join("TFT/Saved/Logs/TFT.log");
        let file = File::open(&path).unwrap();
        let mut counts = [0; 3];
        use std::io::BufRead;
        for line in std::io::BufReader::new(file).lines().map_while(Result::ok) {
            match crate::detection::marker(&line) {
                Some(Phase::Lobby) => counts[0] += 1,
                Some(Phase::Loading) => counts[1] += 1,
                Some(Phase::InGame) => counts[2] += 1,
                _ => {}
            }
        }
        assert!(counts.iter().all(|n| *n > 0));
        let phase = Tail::default().read(&path, ProcessSession { pid: 1, started: 0 }).unwrap();
        assert!(matches!(phase, Phase::Lobby | Phase::Offline));
        println!("historical TFT lifecycle: lobby={}, loading={}, match={}, final={phase:?}", counts[0], counts[1], counts[2]);
        assert_eq!(Tail::default().read(&path, ProcessSession { pid: 1, started: 99999999999999999 }), Ok(Phase::Unknown));
    }
}
