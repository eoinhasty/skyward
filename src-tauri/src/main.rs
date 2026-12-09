//! Skyward's own window. The launcher itself is still the Python server (skyward/launcher): this app starts it
//! on a free port with --shell, shows its page, and does what the server asks of the window through lines on
//! the server's output:
//!   skyward: open URL   show the window on URL (the launcher's page, or the recap after a game)
//!   skyward: show       bring the window to the front, loading the launcher if it's on the blank page
//!   skyward: hide       hide the window (the game is running) and drop the page to save memory
//!   skyward: restart    the setup was saved: start the server again on the same port once this one ends
//! The server ending for any other reason ends the app. Closing the window asks the server what to do
//! (POST /api/hide: it quits, or keeps watching the game with the window hidden). While the window is hidden, a
//! tray icon can open it again or quit. A second start of the app brings this window forward instead. The
//! window comes back at the size and place it was left.
//!
//! The window has no Windows title bar: titlebar.js, put into every page it shows, draws the launcher's own,
//! and may only drag, minimise, maximise and close the window. Its edges resize it as usual.
//!
//! Options, besides those passed on to the server (--dry-launch, --demo, --setup, ...):
//!   --port=N           this port instead of a free one (tests: 47399)
//!   --hidden           never show the window or play a sound (tests); implies the server's --no-window, so no
//!                      dialogs either
//!   --devtools-port=N  the page can be driven over the DevTools protocol on this port (tests)
//!   --with-tray        with --hidden: keep the tray icon and the window memory (their tests; the icon shows)
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use tauri::ipc::CapabilityBuilder;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_window_state::StateFlags;

const MAIN: &str = "main";
const TRAY: &str = "tray";
/// The app's own blank page (splash/index.html), as WebView2 serves it. (The window's address can't be read
/// for it at the start: it is about:blank until the page loads.)
const SPLASH: &str = "http://tauri.localhost/index.html";
/// What the top bar may do with the window, and nothing else.
const WINDOW_PERMISSIONS: &[&str] = &[
    "core:window:allow-start-dragging",
    "core:window:allow-internal-toggle-maximize",
    "core:window:allow-toggle-maximize",
    "core:window:allow-minimize",
    "core:window:allow-is-maximized",
    "core:window:allow-close",
];
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct Opts {
    port: u16,
    hidden: bool,
    tray: bool, // the tray icon and the window memory: off in hidden test runs unless asked for
    devtools_port: Option<u16>,
    server_args: Vec<String>,
}

impl Opts {
    fn from_args() -> Opts {
        let mut o = Opts {
            port: 0,
            hidden: false,
            tray: false,
            devtools_port: None,
            server_args: vec![],
        };
        let mut with_tray = false;
        for a in std::env::args().skip(1) {
            if let Some(v) = a.strip_prefix("--port=") {
                o.port = v.parse().unwrap_or(0);
            } else if let Some(v) = a.strip_prefix("--devtools-port=") {
                o.devtools_port = v.parse().ok();
            } else if a == "--hidden" {
                o.hidden = true;
            } else if a == "--with-tray" {
                with_tray = true;
            } else {
                o.server_args.push(a);
            }
        }
        o.tray = !o.hidden || with_tray;
        if o.hidden && !o.server_args.iter().any(|a| a == "--no-window") {
            o.server_args.push("--no-window".into());
        }
        if o.port == 0 {
            o.port = free_port();
        }
        o
    }

    /// A test run keeps its own browser data, as it keeps its own settings.
    fn dry(&self) -> bool {
        self.server_args
            .iter()
            .any(|a| a == "--dry-launch" || a == "--demo")
    }

    fn base(&self) -> String {
        format!("http://127.0.0.1:{}/", self.port)
    }
}

/// What the app knows about its window.
struct Shell {
    opts: Opts,
    loaded: AtomicBool, // the launcher's page is in the window (not the blank one)
    icon: AtomicBool,   // the window has the launcher's own icon
}

fn free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .unwrap_or(47321)
}

/// The folder holding the skyward package: SKYWARD_ROOT, else the repository this app was built in.
fn repo_root() -> PathBuf {
    std::env::var_os("SKYWARD_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(".."))
}

/// The bundled server (src-tauri/server.spec): SKYWARD_SERVER, else skyward-server\skyward-server.exe beside the
/// app (as installed). None with SKYWARD_PYTHON set, or with no bundle (a build from the repository).
fn bundled_server() -> Option<PathBuf> {
    if let Some(exe) = std::env::var_os("SKYWARD_SERVER") {
        return Some(exe.into());
    }
    if std::env::var_os("SKYWARD_PYTHON").is_some() {
        return None;
    }
    let exe = std::env::current_exe()
        .ok()?
        .parent()?
        .join("skyward-server")
        .join("skyward-server.exe");
    exe.is_file().then_some(exe)
}

/// The server: the bundled one, else Python running the repository's code.
fn start_server(port: u16, args: &[String]) -> std::io::Result<Child> {
    let mut cmd = match bundled_server() {
        Some(exe) => {
            let mut c = Command::new(&exe);
            if let Some(dir) = exe.parent() {
                c.current_dir(dir);
            }
            c
        }
        None => {
            let mut c = Command::new(
                std::env::var_os("SKYWARD_PYTHON").unwrap_or_else(|| "pythonw".into()),
            );
            c.args(["-m", "skyward.launcher"]).current_dir(repo_root());
            c
        }
    };
    cmd.arg("--shell")
        .arg(format!("--port={port}"))
        .args(args)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::piped()) // the server sees it close when the app ends, however it ends
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .creation_flags(CREATE_NO_WINDOW)
        .spawn()
}

/// One request to the server, HTTP/1.0 (it closes the line after answering) -> the body, or None.
fn http(port: u16, method: &str, path: &str) -> Option<Vec<u8>> {
    let addr = ([127, 0, 0, 1], port).into();
    let mut s = TcpStream::connect_timeout(&addr, Duration::from_secs(2)).ok()?;
    s.set_read_timeout(Some(Duration::from_secs(10))).ok()?;
    let body = if method == "POST" { "{}" } else { "" };
    write!(
        s,
        "{method} {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}",
        body.len()
    )
    .ok()?;
    let mut answer = Vec::new();
    s.read_to_end(&mut answer).ok()?;
    let split = answer.windows(4).position(|w| w == b"\r\n\r\n")?;
    let ok = answer.starts_with(b"HTTP/1.0 200") || answer.starts_with(b"HTTP/1.1 200");
    ok.then(|| answer[split + 4..].to_vec())
}

/// Show the window, on `url` if given, else on the launcher if the blank page is in it.
fn open(app: &AppHandle, url: Option<&str>) {
    let shell = app.state::<Shell>();
    let Some(w) = app.get_webview_window(MAIN) else {
        return;
    };
    let to = match url {
        Some(u) => Some(u.to_string()),
        None if !shell.loaded.load(Ordering::SeqCst) => Some(shell.opts.base()),
        None => None,
    };
    if let Some(Ok(u)) = to.map(|t| Url::parse(&t)) {
        if w.navigate(u).is_ok() {
            shell.loaded.store(true, Ordering::SeqCst);
        }
    }
    show_tray(app, false);
    if !shell.opts.hidden {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
    if !shell.icon.swap(true, Ordering::SeqCst) {
        let (app, port) = (app.clone(), shell.opts.port);
        std::thread::spawn(move || set_icon(&app, port));
    }
}

/// The launcher's icon (the emblem built from the player's game, or the plain one) on the window and taskbar.
fn set_icon(app: &AppHandle, port: u16) {
    for _ in 0..20 {
        if let Some(png) = http(port, "GET", "/icon.png") {
            if let Ok(img) = tauri::image::Image::from_bytes(&png) {
                if let Some(t) = app.tray_by_id(TRAY) {
                    let _ = t.set_icon(Some(img.clone()));
                }
                if let Some(w) = app.get_webview_window(MAIN) {
                    let _ = w.set_icon(img);
                }
            }
            return;
        }
        std::thread::sleep(Duration::from_millis(500));
    }
}

/// A second start of the app, or the tray: ask the server to show the window, so it knows the window is back;
/// show it here if no server answers.
fn bring_forward(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        if http(app.state::<Shell>().opts.port, "POST", "/api/show").is_none() {
            open(&app, None);
        }
    });
}

/// The tray's Quit: the server quits (after a last backup), which ends the app; or the app ends if none answers.
fn quit(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        if http(app.state::<Shell>().opts.port, "POST", "/api/quit").is_none() {
            app.exit(0);
        }
    });
}

/// The tray icon, there only while the window is hidden behind the game.
fn make_tray(app: &tauri::App) -> tauri::Result<()> {
    let menu = Menu::with_items(
        app,
        &[
            &MenuItem::with_id(app, "open", "Open Skyward", true, None::<&str>)?,
            &MenuItem::with_id(app, "quit", "Quit Skyward", true, None::<&str>)?,
        ],
    )?;
    let mut tray = TrayIconBuilder::with_id(TRAY)
        .tooltip("Skyward: watching the game")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, e| match e.id().as_ref() {
            "open" => bring_forward(app),
            "quit" => quit(app),
            _ => {}
        })
        .on_tray_icon_event(|tray, e| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = e
            {
                bring_forward(tray.app_handle());
            }
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.build(app)?.set_visible(false)
}

fn show_tray(app: &AppHandle, on: bool) {
    if let Some(t) = app.tray_by_id(TRAY) {
        let _ = t.set_visible(on);
    }
}

fn hide(app: &AppHandle) {
    let shell = app.state::<Shell>();
    let Some(w) = app.get_webview_window(MAIN) else {
        return;
    };
    let _ = w.hide();
    show_tray(app, true);
    if let Ok(blank) = Url::parse(SPLASH) {
        if w.navigate(blank).is_ok() {
            shell.loaded.store(false, Ordering::SeqCst);
        }
    }
}

/// A message on the blank page (the server didn't start, or stopped before showing anything).
fn say(app: &AppHandle, msg: &str) {
    if let Some(w) = app.get_webview_window(MAIN) {
        let _ = w.eval(format!(
            "document.getElementById('msg').textContent = {msg:?}"
        ));
        if !app.state::<Shell>().opts.hidden {
            let _ = w.show();
        }
    }
}

/// Run the server and follow what it asks, starting it again after the setup; end the app when it ends.
fn supervise(app: AppHandle) {
    let (port, mut args) = {
        let shell = app.state::<Shell>();
        (shell.opts.port, shell.opts.server_args.clone())
    };
    let mut shown = false;
    loop {
        let mut child = match start_server(port, &args) {
            Ok(c) => c,
            Err(e) => return say(&app, &format!("Skyward could not start Python ({e}).")),
        };
        let _stdin = child.stdin.take(); // held open while the app runs
        let mut restart = false;
        for line in BufReader::new(child.stdout.take().unwrap()).lines() {
            let Ok(line) = line else { break };
            let Some(cmd) = line.strip_prefix("skyward: ") else {
                continue;
            };
            let (verb, rest) = cmd.split_once(' ').unwrap_or((cmd, ""));
            match verb {
                "open" => {
                    open(&app, Some(rest));
                    shown = true;
                }
                "show" => open(&app, None),
                "hide" => hide(&app),
                "restart" => restart = true,
                _ => {}
            }
        }
        let _ = child.wait();
        if !restart {
            if shown {
                app.exit(0);
            } else {
                say(
                    &app,
                    "Skyward stopped while starting. The details are in launcher.log.",
                );
            }
            return;
        }
        args.retain(|a| a != "--setup");
        if !args.iter().any(|a| a == "--reopened") {
            args.push("--reopened".into()); // the old server may still hold the port for a moment
        }
    }
}

fn main() {
    let opts = Opts::from_args();
    let local = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    let data = local
        .join("Skyward")
        .join(if opts.dry() { "webview.dry" } else { "webview" });
    let mut browser_args = String::from(
        // Tauri's own, then: the menu music may start on its own, and the heartbeat keeps ticking while the
        // window sits behind the game
        "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection \
         --autoplay-policy=no-user-gesture-required --disable-background-timer-throttling \
         --disable-backgrounding-occluded-windows --disable-renderer-backgrounding",
    );
    if let Some(p) = opts.devtools_port {
        browser_args.push_str(&format!(" --remote-debugging-port={p}"));
    }
    if opts.hidden {
        browser_args.push_str(" --mute-audio"); // a test run is never heard
    }
    let (hidden, tray) = (opts.hidden, opts.tray);
    let mut context = tauri::generate_context!();
    if opts.dry() {
        // a test run is an app of its own: a second start finds the other test run, never the player's window
        context.config_mut().identifier.push_str(".dry");
    }

    let mut builder =
        tauri::Builder::default().plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            bring_forward(app)
        }));
    if tray {
        // the window comes back where it was left, at the same size, maximised or not (a test run has its own)
        builder = builder.plugin(
            tauri_plugin_window_state::Builder::new()
                .with_state_flags(StateFlags::SIZE | StateFlags::POSITION | StateFlags::MAXIMIZED)
                .build(),
        );
    }
    let app = builder
        .manage(Shell {
            opts,
            loaded: AtomicBool::new(false),
            icon: AtomicBool::new(false),
        })
        .setup(move |app| {
            // the top bar's buttons and dragging, for the blank page and for the launcher on this run's port only
            let port = app.state::<Shell>().opts.port;
            for (name, remote) in [
                ("blank-page", None),
                ("launcher-page", Some(format!("http://127.0.0.1:{port}/*"))),
            ] {
                let mut cap = CapabilityBuilder::new(name).window(MAIN);
                if let Some(url) = remote {
                    cap = cap.remote(url);
                }
                for p in WINDOW_PERMISSIONS {
                    cap = cap.permission(*p);
                }
                app.add_capability(cap)?;
            }
            WebviewWindowBuilder::new(app, MAIN, WebviewUrl::App("index.html".into()))
                .title("Skyward")
                .decorations(false) // the launcher's own top bar instead (titlebar.js)
                .initialization_script(include_str!("titlebar.js"))
                .inner_size(1440.0, 880.0)
                .min_inner_size(960.0, 600.0)
                .center()
                .background_color(tauri::window::Color(0, 0, 0, 255))
                .visible(!hidden)
                .focused(!hidden)
                .skip_taskbar(hidden)
                .data_directory(data)
                .additional_browser_args(&browser_args)
                .build()?;
            if tray {
                make_tray(app)?;
            }
            let handle = app.handle().clone();
            std::thread::spawn(move || supervise(handle));
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close(); // the server decides: quit, or keep watching the game
                let app = window.app_handle().clone();
                let port = app.state::<Shell>().opts.port;
                std::thread::spawn(move || {
                    if http(port, "POST", "/api/hide").is_none() {
                        app.exit(0); // no server to ask
                    }
                });
            }
        })
        .build(context)
        .expect("the app could not start");
    app.run(|_, event| {
        if let RunEvent::ExitRequested {
            code: None, api, ..
        } = event
        {
            api.prevent_exit(); // hiding the window isn't quitting; the server's end is
        }
    });
}
