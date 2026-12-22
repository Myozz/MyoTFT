//! Opt-in local assistance. Native input is isolated from the pure policy tests.
use serde::{Deserialize, Serialize};
use std::{
    path::{Path, PathBuf},
    sync::Mutex,
};
use tauri::Manager;
#[cfg(windows)]
#[path = "assist_windows.rs"]
mod native;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AssistTarget {
    pub unit_id: String,
    pub name: String,
    pub cost: u32,
    pub quota: u32,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AssistConfig {
    pub dry_run: bool,
    pub auto_roll: bool,
    pub max_rolls: u32,
    pub max_spend: u32,
    pub min_gold: u32,
    pub targets: Vec<AssistTarget>,
}
impl Default for AssistConfig {
    fn default() -> Self {
        Self {
            dry_run: true,
            auto_roll: false,
            max_rolls: 0,
            max_spend: 10,
            min_gold: 20,
            targets: vec![],
        }
    }
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Roi {
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Point {
    pub x: i32,
    pub y: i32,
}
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Calibration {
    pub width: i32,
    pub height: i32,
    pub shop: Option<Roi>,
    pub gold: Option<Roi>,
    pub roll: Option<Point>,
}
impl Calibration {
    pub fn complete(&self) -> bool {
        self.width >= 400
            && self.height >= 300
            && self
                .shop
                .as_ref()
                .is_some_and(|r| valid_roi(r, self.width, self.height) && r.width >= 50)
            && self
                .gold
                .as_ref()
                .is_some_and(|r| valid_roi(r, self.width, self.height))
            && self
                .roll
                .as_ref()
                .is_some_and(|p| p.x >= 0 && p.y >= 0 && p.x < self.width && p.y < self.height)
    }
}
fn valid_roi(r: &Roi, w: i32, h: i32) -> bool {
    r.x >= 0
        && r.y >= 0
        && r.width > 0
        && r.height > 0
        && r.x.checked_add(r.width).is_some_and(|v| v <= w)
        && r.y.checked_add(r.height).is_some_and(|v| v <= h)
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Purchase {
    pub unit_id: String,
    pub count: u32,
}
#[derive(Clone, Debug, Serialize)]
pub struct AssistStatus {
    pub config: AssistConfig,
    pub armed: bool,
    pub running: bool,
    pub rolls: u32,
    pub spent: u32,
    pub purchases: Vec<Purchase>,
    pub message: String,
    pub error: Option<String>,
    pub calibration: Option<Calibration>,
    pub calibrating: Option<String>,
}
pub struct Runtime {
    pub(super) status: AssistStatus,
    pub(super) path: PathBuf,
    pub(super) epoch: u64,
    pub(super) confirmed_empty: Vec<Option<String>>,
}
impl Runtime {
    pub fn load(directory: &Path) -> Self {
        let path = directory.join("assist-calibration.json");
        let calibration = std::fs::read(&path)
            .ok()
            .filter(|b| b.len() < 8192)
            .and_then(|b| serde_json::from_slice::<Calibration>(&b).ok())
            .filter(Calibration::complete);
        Self {
            path,
            epoch: 0,
            confirmed_empty: vec![None; 5],
            status: AssistStatus {
                config: AssistConfig::default(),
                armed: false,
                running: false,
                rolls: 0,
                spent: 0,
                purchases: vec![],
                message: "Disabled; dry-run by default".into(),
                error: None,
                calibration,
                calibrating: None,
            },
        }
    }
    pub(super) fn stop(&mut self, message: &str) {
        self.epoch = self.epoch.wrapping_add(1);
        self.status.armed = false;
        self.status.running = false;
        self.status.message = message.into();
    }
    pub(super) fn fail(&mut self, error: &str) {
        self.stop("Stopped safely");
        self.status.error = Some(error.into());
    }
}
fn normalize_name(name: &str) -> String {
    // Offline Data Dragon 16.24.1 en_US comparison: the only differing champion label.
    let name = if name == "Wukong" {
        "Ngộ Không"
    } else {
        name
    };
    name.chars()
        .filter(|c| c.is_alphanumeric())
        .flat_map(char::to_lowercase)
        .collect()
}
fn canonical_names() -> &'static std::collections::HashMap<String, Vec<String>> {
    static NAMES: std::sync::OnceLock<std::collections::HashMap<String, Vec<String>>> =
        std::sync::OnceLock::new();
    NAMES.get_or_init(|| {
        let mut result = std::collections::HashMap::<String, Vec<String>>::new();
        if let Ok(data) = serde_json::from_str::<serde_json::Value>(include_str!(
            "../../src/data/tft-assets.json"
        )) {
            if let Some(units) = data["champions"].as_object() {
                for (id, unit) in units {
                    if let Some(name) = unit["name"].as_str() {
                        result
                            .entry(normalize_name(name))
                            .or_default()
                            .push(id.clone());
                    }
                }
            }
        }
        result
    })
}
fn validate(c: &AssistConfig) -> Result<(), String> {
    if c.max_rolls > 30
        || !(1..=100).contains(&c.max_spend)
        || c.min_gold > 100
        || c.targets.len() > 32
    {
        return Err("Invalid assistance limits".into());
    }
    let data: serde_json::Value =
        serde_json::from_str(include_str!("../../src/data/tft-assets.json"))
            .map_err(|_| "Invalid bundled catalog")?;
    let units = data["champions"]
        .as_object()
        .ok_or("Missing bundled catalog")?;
    let mut seen = std::collections::HashSet::new();
    for t in &c.targets {
        let u = units.get(&t.unit_id).ok_or("Unknown target")?;
        if !seen.insert(&t.unit_id)
            || !(1..=9).contains(&t.quota)
            || !(1..=10).contains(&t.cost)
            || u["name"].as_str() != Some(&t.name)
            || u["cost"].as_u64() != Some(u64::from(t.cost))
        {
            return Err("Target must match bundled identity/name/cost and quota 1..9".into());
        }
        if canonical_names()
            .get(&normalize_name(&t.name))
            .map_or(0, Vec::len)
            != 1
        {
            return Err("Ambiguous canonical name; target ignored".into());
        }
    }
    Ok(())
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub(super) enum Action {
    Buy(usize, u32),
    Roll,
}
fn affordable(c: &AssistConfig, spent: u32, gold: u32, cost: u32) -> bool {
    spent.checked_add(cost).is_some_and(|n| n <= c.max_spend)
        && gold.checked_sub(cost).is_some_and(|n| n >= c.min_gold)
}
fn choose(
    c: &AssistConfig,
    rolls: u32,
    spent: u32,
    purchases: &[Purchase],
    gold: u32,
    names: &[String],
) -> Option<Action> {
    if c.targets.is_empty()
        || c.targets.iter().all(|t| {
            purchases
                .iter()
                .find(|p| p.unit_id == t.unit_id)
                .is_some_and(|p| p.count >= t.quota)
        })
    {
        return None;
    }
    for (i, name) in names.iter().enumerate() {
        for t in &c.targets {
            if normalize_name(name) == normalize_name(&t.name)
                && purchases
                    .iter()
                    .find(|p| p.unit_id == t.unit_id)
                    .map_or(0, |p| p.count)
                    < t.quota
                && affordable(c, spent, gold, t.cost)
            {
                return Some(Action::Buy(i, t.cost));
            }
        }
    }
    // A visible goal must never be rolled away just because its purchase exceeds a limit.
    if names.iter().any(|name| {
        c.targets.iter().any(|t| {
            normalize_name(name) == normalize_name(&t.name)
                && purchases
                    .iter()
                    .find(|p| p.unit_id == t.unit_id)
                    .map_or(0, |p| p.count)
                    < t.quota
        })
    }) {
        return None;
    }
    if names.iter().any(|name| {
        !name.trim().is_empty()
            && canonical_names()
                .get(&normalize_name(name))
                .is_none_or(|ids| ids.len() != 1)
    }) {
        return None;
    }
    (c.auto_roll && rolls < c.max_rolls && affordable(c, spent, gold, 2)).then_some(Action::Roll)
}
fn select_action(runtime: &Runtime, frame: &Frame) -> Option<Action> {
    let action = choose(
        &runtime.status.config,
        runtime.status.rolls,
        runtime.status.spent,
        &runtime.status.purchases,
        frame.gold,
        &frame.names,
    )?;
    if action == Action::Roll
        && frame.names.iter().enumerate().any(|(index, name)| {
            name.trim().is_empty()
                && (frame.hashes.get(index).is_none()
                    || runtime.confirmed_empty.get(index).and_then(Option::as_ref)
                        != frame.hashes.get(index))
        })
    {
        return None;
    }
    Some(action)
}
fn reserve_action(runtime: &mut Runtime, action: Action, frame: &Frame) -> Result<(), String> {
    if !runtime.status.armed || select_action(runtime, frame) != Some(action) {
        return Err("Cancelled or changed action before dispatch".into());
    }
    match action {
        Action::Buy(index, cost) => {
            let id = runtime
                .status
                .config
                .targets
                .iter()
                .find(|target| normalize_name(&target.name) == normalize_name(&frame.names[index]))
                .ok_or("Unknown purchase identity")?
                .unit_id
                .clone();
            runtime.status.spent += cost;
            if let Some(purchase) = runtime
                .status
                .purchases
                .iter_mut()
                .find(|p| p.unit_id == id)
            {
                purchase.count += 1;
            } else {
                runtime.status.purchases.push(Purchase {
                    unit_id: id,
                    count: 1,
                });
            }
        }
        Action::Roll => {
            runtime.status.spent += 2;
            runtime.status.rolls += 1;
        }
    }
    Ok(())
}
#[derive(Default)]
pub(super) struct Gate {
    released: bool,
}
impl Gate {
    pub(super) fn update(&mut self, eligible: bool, held: bool) -> bool {
        if !held {
            self.released = true;
            return false;
        }
        if !eligible {
            self.released = false;
            return false;
        }
        self.released
    }
}
#[derive(Clone, Debug, Deserialize)]
pub(super) struct Frame {
    pub captured_ms: u64,
    pub gold: u32,
    pub names: Vec<String>,
    pub hashes: Vec<String>,
}
fn fresh(epoch: u64, current: u64, captured: u64, now: u64) -> bool {
    epoch == current && now >= captured && now - captured <= 1500
}
fn verified(a: &Frame, b: &Frame, action: Action) -> bool {
    match action {
        Action::Buy(i, cost) => {
            a.gold.checked_sub(cost) == Some(b.gold)
                && a.names.get(i) != b.names.get(i)
                && a.hashes.get(i) != b.hashes.get(i)
        }
        Action::Roll => a.gold.checked_sub(2) == Some(b.gold) && a.hashes != b.hashes,
    }
}
#[tauri::command]
pub fn assist_status(state: tauri::State<'_, Mutex<Runtime>>) -> Result<AssistStatus, String> {
    Ok(state.lock().map_err(|_| "Assist busy")?.status.clone())
}
#[tauri::command]
pub fn assist_configure(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Mutex<Runtime>>,
    config: AssistConfig,
) -> Result<(), String> {
    if window.label() != "main" {
        return Err("Companion only".into());
    }
    validate(&config)?;
    let mut r = state.lock().map_err(|_| "Assist busy")?;
    r.stop("Configuration changed; re-arm explicitly");
    r.status.config = config;
    r.status.error = None;
    Ok(())
}
#[tauri::command]
pub fn assist_action(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, Mutex<Runtime>>,
    action: String,
) -> Result<(), String> {
    if action != "disarm" && window.label() != "main" {
        return Err("Companion only".into());
    }
    let mut r = state.lock().map_err(|_| "Assist busy")?;
    match action.as_str() {
        "disarm" => {
            r.stop("Disarmed");
            r.status.calibrating = None;
        }
        "arm" => {
            validate(&r.status.config)?;
            if r.status.config.targets.is_empty()
                || !r
                    .status
                    .calibration
                    .as_ref()
                    .is_some_and(Calibration::complete)
            {
                return Err("Calibrate all regions and select targets first".into());
            }
            r.stop("Release F8, then hold F8 in TFT");
            r.status.armed = true;
            r.status.rolls = 0;
            r.status.spent = 0;
            r.status.purchases.clear();
            r.confirmed_empty.fill(None);
            r.status.error = None;
            r.status.calibrating = None;
        }
        "calibrate_shop" | "calibrate_gold" | "calibrate_roll" => {
            r.stop("Focus TFT; press F6 at requested point(s)");
            r.status.calibrating = Some(action.trim_start_matches("calibrate_").into());
        }
        "clear_calibration" => {
            r.stop("Calibration cleared");
            r.status.calibration = None;
            r.status.calibrating = None;
            match std::fs::remove_file(&r.path) {
                Ok(()) => {}
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
                Err(_) => return Err("Cannot remove calibration".into()),
            }
        }
        _ => return Err("Unknown assist action".into()),
    }
    Ok(())
}
pub fn start(app: &tauri::AppHandle) {
    #[cfg(windows)]
    native::start(app);
    #[cfg(not(windows))]
    {
        let _ = app;
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn blank_slot_blocks_roll_unless_it_is_the_unchanged_verified_purchase_result() {
        let dir = tempfile::tempdir().unwrap();
        let mut runtime = Runtime::load(dir.path());
        runtime.status.config = config();
        let mut frame = Frame {
            captured_ms: 0,
            gold: 10,
            names: vec![
                "Jax".into(),
                "".into(),
                "Nasus".into(),
                "Leona".into(),
                "Kennen".into(),
            ],
            hashes: vec![
                "a".into(),
                "empty-after-buy".into(),
                "c".into(),
                "d".into(),
                "e".into(),
            ],
        };
        assert_eq!(select_action(&runtime, &frame), None);
        runtime.confirmed_empty[1] = Some("empty-after-buy".into());
        assert_eq!(select_action(&runtime, &frame), Some(Action::Roll));
        frame.hashes[1] = "changed-or-occluded".into();
        assert_eq!(select_action(&runtime, &frame), None);
    }
    #[test]
    fn input_reservation_remains_counted_when_disarmed_before_verification() {
        let dir = tempfile::tempdir().unwrap();
        let mut runtime = Runtime::load(dir.path());
        runtime.status.config = config();
        runtime.status.armed = true;
        let frame = Frame {
            captured_ms: 0,
            gold: 10,
            names: vec!["Ahri".into()],
            hashes: vec!["a".into()],
        };
        reserve_action(&mut runtime, Action::Buy(0, 4), &frame).unwrap();
        runtime.stop("Concurrent operator cancellation after dispatch");
        assert_eq!(runtime.status.spent, 4);
        assert_eq!(runtime.status.purchases[0].count, 1);
        assert!(reserve_action(&mut runtime, Action::Buy(0, 4), &frame).is_err());
    }
    fn config() -> AssistConfig {
        AssistConfig {
            dry_run: true,
            auto_roll: true,
            max_rolls: 2,
            max_spend: 8,
            min_gold: 5,
            targets: vec![AssistTarget {
                unit_id: "DA_19_Ahri".into(),
                name: "Ahri".into(),
                cost: 4,
                quota: 1,
            }],
        }
    }
    #[test]
    fn visible_unaffordable_target_never_rolls_past_goal() {
        assert_eq!(choose(&config(), 0, 0, &[], 8, &["Ahri".into()]), None);
    }
    #[test]
    fn punctuation_is_exact_after_safe_normalization() {
        assert_eq!(normalize_name("Kai'Sa"), normalize_name("Kai\"Sa"));
        assert_ne!(normalize_name("Ahri"), normalize_name("Ahrl"));
    }
    #[test]
    fn defaults_never_arm_or_enable_input() {
        let r = Runtime::load(Path::new("D:/Temp/MyoTFT/nonexistent-assist-test"));
        assert!(!r.status.armed);
        assert!(r.status.config.dry_run);
    }
    #[test]
    fn canonical_validation_rejects_spoofed_cost_and_ambiguous_name() {
        let mut c = config();
        assert!(validate(&c).is_ok());
        c.targets[0].cost = 1;
        assert!(validate(&c).is_err());
        c.targets[0] = AssistTarget {
            unit_id: "DA_AkaliKDA19".into(),
            name: "Akali".into(),
            cost: 5,
            quota: 1,
        };
        assert!(validate(&c).is_err());
    }
    #[test]
    fn budget_floor_and_quota_are_hard_limits() {
        let c = config();
        assert!(affordable(&c, 0, 9, 4));
        assert!(!affordable(&c, 0, 8, 4));
        assert!(!affordable(&c, 5, 20, 4));
        assert_eq!(
            choose(
                &c,
                0,
                0,
                &[Purchase {
                    unit_id: "DA_19_Ahri".into(),
                    count: 1
                }],
                9,
                &["Ahri".into()]
            ),
            None
        );
    }
    #[test]
    fn roll_limit_and_missing_ocr_never_click() {
        let c = config();
        assert_eq!(choose(&c, 2, 0, &[], 10, &[String::new()]), None);
        assert_eq!(choose(&c, 0, 0, &[], 5, &[String::new()]), None);
    }
    #[test]
    fn release_and_focus_require_fresh_hold() {
        let mut g = Gate::default();
        assert!(!g.update(true, true));
        assert!(!g.update(false, true));
        assert!(!g.update(true, true));
        assert!(!g.update(true, false));
        assert!(g.update(true, true));
        assert!(!g.update(false, true));
        assert!(!g.update(true, true));
    }
    #[test]
    fn stale_epoch_and_screenshot_rejected() {
        assert!(!fresh(1, 2, 100, 101));
        assert!(!fresh(1, 1, 100, 2000));
        assert!(fresh(1, 1, 100, 200));
    }
    #[test]
    fn verification_requires_both_shop_change_and_exact_gold_delta() {
        let a = Frame {
            captured_ms: 0,
            gold: 10,
            names: vec!["Ahri".into()],
            hashes: vec!["a".into()],
        };
        let mut b = a.clone();
        b.gold = 6;
        assert!(!verified(&a, &b, Action::Buy(0, 4)));
        b.names[0] = String::new();
        b.hashes[0] = "b".into();
        assert!(verified(&a, &b, Action::Buy(0, 4)));
        b.gold = 5;
        assert!(!verified(&a, &b, Action::Buy(0, 4)));
    }
}
