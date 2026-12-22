#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod detection;
mod overlay;
mod assist;

use tauri::Manager;

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            app.manage(std::sync::Mutex::new(overlay::Runtime::load(&app.path().app_data_dir()?)));
            app.manage(std::sync::Mutex::new(assist::Runtime::load(&app.path().app_data_dir()?)));
            tauri::WebviewWindowBuilder::new(app, "overlay", tauri::WebviewUrl::App("index.html?overlay=1".into()))
                .title("MyoTFT Overlay")
                .inner_size(360.0, 420.0).min_inner_size(300.0, 200.0)
                .decorations(false).always_on_top(true).skip_taskbar(true)
                .focused(false).focusable(false).visible(false).build()?;
            overlay::start(app.handle());
            assist::start(app.handle());
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "main" && matches!(event, tauri::WindowEvent::Destroyed) {
                window.app_handle().exit(0);
            }
        })
        .invoke_handler(tauri::generate_handler![overlay::overlay_status, overlay::overlay_configure, overlay::overlay_action,
            assist::assist_status, assist::assist_configure, assist::assist_action])
        .run(tauri::generate_context!())
        .expect("Không thể khởi động MyoTFT");
}
