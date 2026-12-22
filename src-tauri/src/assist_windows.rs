use super::*;
use crate::detection::{windows as detection, GameRect, Phase, ProcessSession};
use std::{
    io::Read,
    os::windows::process::CommandExt,
    process::{Command, Stdio},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
use windows_sys::Win32::{
    Foundation::POINT,
    UI::{
        Input::KeyboardAndMouse::*,
        WindowsAndMessaging::{
            GetCursorPos, GetSystemMetrics, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN,
            SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
        },
    },
};
fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}
fn key(code: i32) -> bool {
    unsafe { GetAsyncKeyState(code) & i16::MIN != 0 }
}
fn context(app: &tauri::AppHandle) -> bool {
    app.state::<Mutex<crate::overlay::Runtime>>()
        .lock()
        .is_ok_and(|r| r.assist_context().0 == Phase::InGame)
}
fn eligible(app: &tauri::AppHandle, session: &ProcessSession, rect: &GameRect, epoch: u64) -> bool {
    !key(0x1b)
        && key(0x77)
        && context(app)
        && detection::process().ok().flatten().as_ref() == Some(session)
        && detection::foreground(session.pid).as_ref() == Some(rect)
        && app
            .state::<Mutex<Runtime>>()
            .lock()
            .is_ok_and(|r| r.status.armed && r.epoch == epoch)
}
fn scan(
    app: &tauri::AppHandle,
    session: &ProcessSession,
    rect: &GameRect,
    epoch: u64,
    c: &Calibration,
) -> Result<Frame, String> {
    let dir = tempfile::tempdir().map_err(|_| "Cannot create OCR scratch directory")?;
    let script = dir.path().join("shop_ocr.ps1");
    let request = dir.path().join("request.json");
    let output = dir.path().join("output.json");
    std::fs::write(&script, include_str!("shop_ocr.ps1")).map_err(|_| "Cannot stage OCR helper")?;
    std::fs::write(
        &request,
        serde_json::to_vec(&serde_json::json!({"x":rect.x,"y":rect.y,"calibration":c}))
            .map_err(|_| "Cannot serialize OCR regions")?,
    )
    .map_err(|_| "Cannot stage OCR request")?;
    let file = std::fs::File::create(&output).map_err(|_| "Cannot stage OCR output")?;
    let mut child = Command::new("powershell.exe")
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
        ])
        .arg(&script)
        .arg("-RequestPath")
        .arg(&request)
        .creation_flags(0x08000000)
        .stdout(Stdio::from(file))
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "Cannot start Windows OCR")?;
    let start = Instant::now();
    loop {
        if !eligible(app, session, rect, epoch) || start.elapsed() > Duration::from_secs(12) {
            let _ = child.kill();
            let _ = child.wait();
            return Err("OCR cancelled or timed out".into());
        }
        match child.try_wait() {
            Ok(Some(exit)) => {
                if !exit.success() {
                    return Err("Windows OCR failed; check English OCR and calibration".into());
                }
                break;
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(20)),
            Err(_) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err("OCR worker failed".into());
            }
        }
    }
    let mut bytes = vec![];
    std::fs::File::open(output)
        .map_err(|_| "Missing OCR result")?
        .take(8193)
        .read_to_end(&mut bytes)
        .map_err(|_| "Unreadable OCR result")?;
    if bytes.len() > 8192 {
        return Err("Oversized OCR output".into());
    }
    let frame: Frame = serde_json::from_slice(&bytes).map_err(|_| "Invalid OCR result")?;
    if frame.names.len() != 5
        || frame.hashes.len() != 5
        || frame.gold > 100
        || !fresh(epoch, epoch, frame.captured_ms, now())
    {
        return Err("Stale or invalid OCR frame; no input sent".into());
    }
    Ok(frame)
}
fn click(
    app: &tauri::AppHandle,
    session: &ProcessSession,
    rect: &GameRect,
    epoch: u64,
    p: &Point,
    action: Action,
    before: &Frame,
) -> Result<(), String> {
    // No test path invokes this function. Down/up are one SendInput batch, never a held button.
    if !eligible(app, session, rect, epoch) {
        return Err("Input gate closed".into());
    }
    unsafe {
        let x0 = GetSystemMetrics(SM_XVIRTUALSCREEN);
        let y0 = GetSystemMetrics(SM_YVIRTUALSCREEN);
        let w = GetSystemMetrics(SM_CXVIRTUALSCREEN);
        let h = GetSystemMetrics(SM_CYVIRTUALSCREEN);
        let x = rect.x + p.x;
        let y = rect.y + p.y;
        if w <= 1 || h <= 1 || x < x0 || y < y0 || x >= x0 + w || y >= y0 + h {
            return Err("Click outside virtual desktop".into());
        }
        let input = |flags| INPUT {
            r#type: INPUT_MOUSE,
            Anonymous: INPUT_0 {
                mi: MOUSEINPUT {
                    dx: ((i64::from(x - x0) * 65535) / i64::from(w - 1)) as i32,
                    dy: ((i64::from(y - y0) * 65535) / i64::from(h - 1)) as i32,
                    mouseData: 0,
                    dwFlags: flags,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        let inputs = [
            input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK),
            input(MOUSEEVENTF_LEFTDOWN),
            input(MOUSEEVENTF_LEFTUP),
        ];
        let state = app.state::<Mutex<Runtime>>();
        let mut r = state.lock().map_err(|_| "Assist busy")?;
        if !r.status.armed
            || r.epoch != epoch
            || !fresh(epoch, r.epoch, before.captured_ms, now())
            || !eligible_without_lock(app, session, rect)
        {
            return Err("Input gate closed".into());
        }
        // Reserve BEFORE dispatch under the same lock: cancellation/configuration cannot
        // interleave between the mouse event and spend/quota accounting. No uncertain refund.
        reserve_action(&mut r, action, before)?;
        if SendInput(
            inputs.len() as u32,
            inputs.as_ptr(),
            std::mem::size_of::<INPUT>() as i32,
        ) != inputs.len() as u32
        {
            // Best effort release only if the OS accepted a partial batch; never request elevation.
            let release = input(MOUSEEVENTF_LEFTUP);
            let _ = SendInput(1, &release, std::mem::size_of::<INPUT>() as i32);
            r.fail("SendInput blocked or partial; attempted spend retained; explicitly re-arm");
            return Err("SendInput blocked or partial (possibly UIPI); disarmed".into());
        }
    }
    Ok(())
}
fn calibrate(
    r: &mut Runtime,
    session: &ProcessSession,
    rect: &GameRect,
    first: &mut Option<(String, ProcessSession, GameRect, Point)>,
) {
    let Some(kind) = r.status.calibrating.clone() else {
        *first = None;
        return;
    };
    let mut cursor = POINT { x: 0, y: 0 };
    if unsafe { GetCursorPos(&mut cursor) } == 0 {
        r.fail("Cannot read calibration cursor");
        return;
    }
    let p = Point {
        x: cursor.x - rect.x,
        y: cursor.y - rect.y,
    };
    if p.x < 0 || p.y < 0 || p.x >= rect.width || p.y >= rect.height {
        r.fail("Calibration point outside TFT");
        return;
    }
    let mut c = r.status.calibration.clone().unwrap_or_default();
    if c.width != rect.width || c.height != rect.height {
        c = Calibration {
            width: rect.width,
            height: rect.height,
            ..Default::default()
        };
    }
    if kind == "roll" {
        c.roll = Some(p);
    } else if let Some((old_kind, old_session, old_rect, a)) = first.take() {
        if old_kind != kind || &old_session != session || old_rect != *rect {
            r.fail("Calibration session changed; restart calibration");
            return;
        }
        let roi = Roi {
            x: a.x.min(p.x),
            y: a.y.min(p.y),
            width: (a.x - p.x).abs(),
            height: (a.y - p.y).abs(),
        };
        if !valid_roi(&roi, c.width, c.height) || (kind == "shop" && roi.width < 50) {
            r.fail("Invalid calibration rectangle");
            return;
        }
        if kind == "shop" {
            c.shop = Some(roi);
        } else {
            c.gold = Some(roi);
        }
    } else {
        *first = Some((kind, session.clone(), rect.clone(), p));
        r.status.message = "Press F6 at opposite corner".into();
        return;
    }
    r.status.calibration = Some(c.clone());
    r.status.calibrating = None;
    r.status.message = "Calibration recorded".into();
    if let Some(parent) = r.path.parent() {
        if std::fs::create_dir_all(parent).is_err() {
            r.fail("Cannot save calibration");
            return;
        }
    }
    let saved = (|| -> Result<(), Box<dyn std::error::Error>> {
        use std::io::Write;
        let mut file = tempfile::NamedTempFile::new_in(
            r.path.parent().ok_or("Missing calibration directory")?,
        )?;
        file.write_all(&serde_json::to_vec(&c)?)?;
        file.as_file().sync_all()?;
        file.persist(&r.path)?;
        Ok(())
    })();
    if saved.is_err() {
        r.fail("Cannot atomically save calibration");
    }
}
pub fn start(app: &tauri::AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        let mut gate = Gate::default();
        let mut first = None;
        let mut f6 = false;
        let mut session_bound: Option<ProcessSession> = None;
        let mut armed_epoch = 0;
        loop {
            std::thread::sleep(Duration::from_millis(35));
            let state = app.state::<Mutex<Runtime>>();
            let Ok(mut r) = state.lock() else {
                continue;
            };
            if key(0x1b) {
                r.stop("Escape: disarmed");
                r.status.calibrating = None;
                first = None;
            }
            let process = detection::process().ok().flatten();
            let rect = process.as_ref().and_then(|p| detection::foreground(p.pid));
            let pressed = key(0x75);
            if pressed && !f6 {
                if let (Some(s), Some(rect)) = (&process, &rect) {
                    calibrate(&mut r, s, rect, &mut first);
                }
            }
            f6 = pressed;
            if !r.status.armed {
                gate = Gate::default();
                session_bound = None;
                continue;
            }
            if r.epoch != armed_epoch {
                gate = Gate::default();
                session_bound = process.clone();
                armed_epoch = r.epoch;
            }
            if session_bound.is_some() && session_bound != process {
                r.fail("TFT process/session changed; re-arm required");
                continue;
            }
            if session_bound.is_none() {
                session_bound = process.clone();
            }
            let Some(c) = r.status.calibration.clone().filter(Calibration::complete) else {
                r.fail("Missing calibration");
                continue;
            };
            if rect
                .as_ref()
                .is_some_and(|v| v.width != c.width || v.height != c.height)
            {
                r.fail("TFT dimensions changed; recalibrate");
                continue;
            }
            let active = rect.is_some() && context(&app);
            let held = key(0x77);
            if !gate.update(active, held) {
                if r.status.running {
                    r.epoch = r.epoch.wrapping_add(1);
                }
                r.status.running = false;
                continue;
            }
            let (Some(s), Some(rect)) = (process, rect) else {
                continue;
            };
            r.status.running = true;
            let epoch = r.epoch;
            drop(r);
            let result = cycle(&app, &s, &rect, epoch, &c);
            if let Err(e) = result {
                if let Ok(mut r) = state.lock() {
                    if r.epoch == epoch {
                        if eligible_without_lock(&app, &s, &rect) {
                            r.fail(&e);
                        } else {
                            r.epoch = r.epoch.wrapping_add(1);
                            r.status.running = false;
                            gate = Gate::default();
                        }
                    }
                }
            }
        }
    });
}
fn eligible_without_lock(app: &tauri::AppHandle, s: &ProcessSession, rect: &GameRect) -> bool {
    key(0x77)
        && !key(0x1b)
        && context(app)
        && detection::process().ok().flatten().as_ref() == Some(s)
        && detection::foreground(s.pid).as_ref() == Some(rect)
}
fn cycle(
    app: &tauri::AppHandle,
    s: &ProcessSession,
    rect: &GameRect,
    epoch: u64,
    c: &Calibration,
) -> Result<(), String> {
    let a = scan(app, s, rect, epoch, c)?;
    let b = scan(app, s, rect, epoch, c)?;
    if a.gold != b.gold || a.names != b.names {
        return Err("OCR shop/gold not stable; stopped".into());
    }
    let state = app.state::<Mutex<Runtime>>();
    let mut r = state.lock().map_err(|_| "Assist busy")?;
    if r.epoch != epoch || !r.status.armed {
        return Err("Cancelled epoch".into());
    }
    let Some(action) = select_action(&r, &b) else {
        r.stop("Quota or budget/roll limit reached; re-arm for new session");
        return Ok(());
    };
    r.status.message = format!(
        "{}: {:?}; gold {}",
        if r.status.config.dry_run {
            "Dry-run only"
        } else {
            "Action"
        },
        action,
        b.gold
    );
    if r.status.config.dry_run {
        r.status.running = false;
        drop(r);
        std::thread::sleep(Duration::from_millis(400));
        return Ok(());
    }
    if !fresh(epoch, r.epoch, b.captured_ms, now()) {
        return Err("Stale pre-click frame".into());
    }
    let p = match action {
        Action::Buy(i, _) => {
            let roi = c.shop.as_ref().ok_or("Missing shop")?;
            Point {
                x: roi.x + ((2 * i + 1) as i32 * roi.width / 10),
                y: roi.y + roi.height / 2,
            }
        }
        Action::Roll => c.roll.clone().ok_or("Missing roll point")?,
    };
    drop(r);
    click(app, s, rect, epoch, &p, action, &b)?;
    std::thread::sleep(Duration::from_millis(180));
    let after = match scan(app, s, rect, epoch, c) {
        Ok(frame) => frame,
        Err(error) => {
            if let Ok(mut r) = state.lock() {
                if r.epoch == epoch {
                    r.fail("Post-input verification cancelled/failed; explicitly re-arm");
                }
            }
            return Err(error);
        }
    };
    if !verified(&b, &after, action) {
        if let Ok(mut r) = state.lock() {
            if r.epoch == epoch {
                r.fail("Post-input verification mismatch; explicitly re-arm");
            }
        }
        return Err(
            "Purchase/roll not confirmed (bench full, OCR or gold mismatch); re-arm required"
                .into(),
        );
    }
    if let Ok(mut r) = state.lock() {
        if r.epoch == epoch {
            match action {
                Action::Buy(index, _) if after.names[index].trim().is_empty() => {
                    r.confirmed_empty[index] = Some(after.hashes[index].clone());
                }
                Action::Roll => r.confirmed_empty.fill(None),
                _ => {}
            }
        }
    }
    Ok(())
}
