//! Only lifecycle markers leave this parser; original log lines never leave Rust.
use serde::Serialize;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Phase {
    #[default]
    Unknown,
    Lobby,
    Loading,
    InGame,
    Offline,
}

pub fn marker(line: &str) -> Option<Phase> {
    if line.contains("LogLoad: LoadMap:") {
        if line.contains("/Mode_Bootstrap/Bootstrap") || line.contains("?GameModeName=Frontend") {
            return Some(Phase::Lobby);
        }
        if line.contains("?game=/Set_") && line.contains("/Modes/BP_Mode_") {
            return Some(Phase::Loading);
        }
    }
    if line.contains("TFT: [Client]") && line.contains("Load completed ")
        && line.contains("Profile[ETFTLoadingBundle::Match]")
        && line.contains("Mode[ETFTLoadingMode::Full]") && line.contains("Background[0]") {
        return Some(Phase::InGame);
    }
    if line.contains("LogExit: Exiting.") { return Some(Phase::Offline); }
    None
}

/// A sortable UTC calendar timestamp; no player keys, server addresses or raw lines retained.
pub fn stamp(line: &str) -> Option<u64> {
    let prefix = line.as_bytes().get(..25)?;
    for (position, expected) in [(0,b'['),(5,b'.'),(8,b'.'),(11,b'-'),(14,b'.'),(17,b'.'),(20,b':'),(24,b']')] {
        if prefix[position] != expected { return None; }
    }
    let digits: String = prefix.iter().filter(|byte| byte.is_ascii_digit()).map(|b| char::from(*b)).collect();
    if digits.len() != 17 { return None; }
    digits.parse().ok()
}

#[derive(Default)]
pub struct Lifecycle {
    pub phase: Phase,
    pending: Vec<u8>,
}

impl Lifecycle {
    pub fn feed(&mut self, bytes: &[u8], earliest: u64) {
        self.pending.extend_from_slice(bytes);
        let mut consumed = 0;
        for (index, byte) in self.pending.iter().enumerate() {
            if *byte != b'\n' { continue; }
            let line = String::from_utf8_lossy(&self.pending[consumed..index]);
            if stamp(&line).is_some_and(|timestamp| timestamp >= earliest) {
                if let Some(phase) = marker(&line) { self.phase = phase; }
            }
            consumed = index + 1;
        }
        self.pending.drain(..consumed);
        // Ignore pathological partial lines rather than allocating unbounded memory.
        if self.pending.len() > 65536 { self.pending.clear(); }
    }
}

#[derive(Clone, Debug, Serialize, Default, PartialEq)]
pub struct GameRect { pub x: i32, pub y: i32, pub width: i32, pub height: i32 }

#[derive(Clone, Debug, PartialEq)]
pub struct ProcessSession { pub pid: u32, pub started: u64 }

#[cfg(windows)]
pub mod windows {
    use super::{GameRect, ProcessSession};
    use std::mem::{size_of, zeroed};
    use windows_sys::Win32::{Foundation::*, Graphics::Gdi::ClientToScreen,
        System::{Diagnostics::ToolHelp::*, Threading::*, Time::FileTimeToSystemTime},
        UI::WindowsAndMessaging::*};

    pub fn process() -> Result<Option<ProcessSession>, ()> {
        // SAFETY: only OS-owned process metadata is queried; handles are always closed.
        unsafe {
            let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
            if snapshot == INVALID_HANDLE_VALUE { return Err(()); }
            let mut entry: PROCESSENTRY32W = zeroed();
            entry.dwSize = size_of::<PROCESSENTRY32W>() as u32;
            let mut found = None;
            let mut ok = Process32FirstW(snapshot, &mut entry);
            while ok != 0 {
                let end = entry.szExeFile.iter().position(|c| *c == 0).unwrap_or(entry.szExeFile.len());
                let name = String::from_utf16_lossy(&entry.szExeFile[..end]);
                if name.eq_ignore_ascii_case("TFTClient-Win64-Shipping.exe") {
                    let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, entry.th32ProcessID);
                    if handle.is_null() { CloseHandle(snapshot); return Err(()); }
                    let (mut created, mut exit, mut kernel, mut user): (FILETIME,FILETIME,FILETIME,FILETIME) = (zeroed(),zeroed(),zeroed(),zeroed());
                    let success = GetProcessTimes(handle, &mut created, &mut exit, &mut kernel, &mut user);
                    CloseHandle(handle);
                    let mut time: SYSTEMTIME = zeroed();
                    if success == 0 || FileTimeToSystemTime(&created, &mut time) == 0 { CloseHandle(snapshot); return Err(()); }
                    let started = u64::from(time.wYear) * 10000000000000 + u64::from(time.wMonth) * 100000000000
                        + u64::from(time.wDay) * 1000000000 + u64::from(time.wHour) * 10000000
                        + u64::from(time.wMinute) * 100000 + u64::from(time.wSecond) * 1000 + u64::from(time.wMilliseconds);
                    if found.is_some() { CloseHandle(snapshot); return Err(()); }
                    found = Some(ProcessSession { pid: entry.th32ProcessID, started });
                }
                ok = Process32NextW(snapshot, &mut entry);
            }
            CloseHandle(snapshot);
            Ok(found)
        }
    }

    pub fn foreground(pid: u32) -> Option<GameRect> {
        // SAFETY: functions only inspect the current foreground window and its geometry.
        unsafe {
            let hwnd = GetForegroundWindow();
            if hwnd.is_null() || IsIconic(hwnd) != 0 || IsWindowVisible(hwnd) == 0 { return None; }
            let mut owner = 0;
            GetWindowThreadProcessId(hwnd, &mut owner);
            if owner != pid { return None; }
            let mut rect: RECT = zeroed();
            let mut origin: POINT = zeroed();
            if GetClientRect(hwnd, &mut rect) == 0 || ClientToScreen(hwnd, &mut origin) == 0 { return None; }
            let width = rect.right - rect.left;
            let height = rect.bottom - rect.top;
            if width < 400 || height < 300 { return None; }
            Some(GameRect { x: origin.x, y: origin.y, width, height })
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn observed_match_then_frontend_lifecycle() {
        assert_eq!(marker("LogLoad: LoadMap: server/Map?game=/Set_19/Modes/BP_Mode_Standard_19.X"), Some(Phase::Loading));
        assert_eq!(marker("TFT: [Client] Loading: Load completed RequestId[16] Profile[ETFTLoadingBundle::Match] Mode[ETFTLoadingMode::Full] Background[0]"), Some(Phase::InGame));
        assert_eq!(marker("LogLoad: LoadMap: /Mode_Bootstrap/Bootstrap?closed"), Some(Phase::Lobby));
        assert_eq!(marker("LogLoad: LoadMap: /Game/Maps/Empty?GameModeName=Frontend19"), Some(Phase::Lobby));
    }

    #[test]
    fn plugin_mounts_background_preloads_and_loose_strings_cannot_start_match() {
        for text in ["Mounted /Set_19/Modes/BP_Mode_Standard", "Load completed Profile[ETFTLoadingBundle::Match] Mode[ETFTLoadingMode::Asset] Background[1]", "gameflow InProgress", "Frontend", "League of Legends"] {
            assert_eq!(marker(text), None);
        }
    }

    #[test]
    fn rejects_stale_sessions_and_partial_records() {
        let mut parser = Lifecycle::default();
        parser.feed(b"[2026.12.16-05.00.00:000]LogLoad: LoadMap: /Mode_Bootstrap/Bootstrap\n", 20261217000000000);
        assert_eq!(parser.phase, Phase::Unknown);
        parser.feed(b"[2026.12.17-05.00.00:000]LogLoad: LoadMap: /Game/Maps/Empty?GameModeName=Front", 20261217000000000);
        assert_eq!(parser.phase, Phase::Unknown);
        parser.feed(b"end19\n", 20261217000000000);
        assert_eq!(parser.phase, Phase::Lobby);
    }

    #[test]
    fn malformed_timestamp_cannot_activate() {
        assert_eq!(stamp("[junk]LogLoad: LoadMap:"), None);
        assert_eq!(stamp("[2026.12.17-05.00.00:123]hello"), Some(20261217050000123));
    }
}
