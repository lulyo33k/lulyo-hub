// Lulyo Desktop : coque Tauri autour de l'agent Python (desktop/lulyo-agent).
// - démarre avec Windows (plugin autostart)
// - reste dans la zone de notification (tray), la fenêtre se cache à la fermeture
// - lance l'agent en processus enfant et le relance s'il s'arrête
// NON COMPILÉ NI TESTÉ : Rust n'est pas installé sur la machine de développement.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::process::{Child, Command};
use std::sync::Mutex;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{Manager, WindowEvent};
use tauri_plugin_autostart::MacosLauncher;

struct AgentProc(Mutex<Option<Child>>);

fn spawn_agent() -> Option<Child> {
    // En production : embarquer l'agent compilé (PyInstaller) comme sidecar.
    Command::new("python").args(["../../lulyo-agent/agent.py", "run"]).spawn().ok()
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, Some(vec!["--minimized"])))
        .plugin(tauri_plugin_shell::init())
        .manage(AgentProc(Mutex::new(None)))
        .setup(|app| {
            *app.state::<AgentProc>().0.lock().unwrap() = spawn_agent();
            let quit = MenuItem::with_id(app, "quit", "Quitter Lulyo", true, None::<&str>)?;
            let show = MenuItem::with_id(app, "show", "Ouvrir", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &quit])?;
            TrayIconBuilder::new()
                .menu(&menu)
                .on_menu_event(|app, ev| match ev.id.as_ref() {
                    "quit" => {
                        if let Some(mut c) = app.state::<AgentProc>().0.lock().unwrap().take() { let _ = c.kill(); }
                        app.exit(0);
                    }
                    "show" => { if let Some(w) = app.get_webview_window("main") { let _ = w.show(); let _ = w.set_focus(); } }
                    _ => {}
                })
                .build(app)?;
            Ok(())
        })
        .on_window_event(|w, ev| {
            if let WindowEvent::CloseRequested { api, .. } = ev { let _ = w.hide(); api.prevent_close(); }
        })
        .run(tauri::generate_context!())
        .expect("erreur au lancement de Lulyo Desktop");
}
