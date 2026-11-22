"""万能估值终端 - 桌面端独立启动器 (支持 PyInstaller 打包与原生窗口运行)。

特性：
1. 复用 backend/app/api/main.py 统一应用工厂，消除双入口安全分叉。
2. 动态绑定检测空闲端口，杜绝端口冲突。
3. 严格限制桌面端 CORS 与静态路径穿越。
4. 关闭桌面窗口时自动清理后台服务与退出。
"""
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

if getattr(sys, "frozen", False) and sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.user32.ShowWindow(ctypes.windll.kernel32.GetConsoleWindow(), 0)
    except Exception:
        pass

if getattr(sys, "frozen", False):
    if hasattr(sys, "_MEIPASS"):
        BASE_DIR = Path(sys._MEIPASS)
    else:
        exe_dir = Path(sys.executable).resolve().parent
        BASE_DIR = exe_dir / "_internal" if (exe_dir / "_internal").exists() else exe_dir
    APP_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
    APP_DIR = BASE_DIR

LOG_FILE = APP_DIR / "app_runtime.log"


def log_msg(msg: str) -> None:
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:
        pass


log_msg(f"Application starting. frozen={getattr(sys, 'frozen', False)}, BASE_DIR={BASE_DIR}, APP_DIR={APP_DIR}")

backend_path = BASE_DIR / "backend"
if str(backend_path) not in sys.path:
    sys.path.insert(0, str(backend_path))
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import uvicorn  # noqa: E402
from app.api.main import create_app  # noqa: E402


def find_free_port(start_port: int = 28188) -> int:
    """通过实际 bind 探测可用本地端口。"""
    for port in range(start_port, start_port + 200):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def create_desktop_app(host: str = "127.0.0.1", port: int = 28188):
    """基于统一应用工厂创建安全的桌面端 FastAPI 实例。"""
    allowed_origins = [f"http://{host}:{port}", f"http://localhost:{port}"]
    frontend_dist = BASE_DIR / "frontend" / "dist"
    return create_app(
        mode="desktop",
        allowed_origins=allowed_origins,
        serve_dist=True,
        dist_dir=frontend_dist,
    )


def run_server(app, host: str, port: int) -> None:
    config = uvicorn.Config(app=app, host=host, port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    server.run()


def wait_for_server(host: str, port: int, timeout: int = 15) -> bool:
    for _ in range(timeout * 10):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.1)
    return False


def find_edge():
    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    ]
    return next((p for p in edge_paths if os.path.exists(p)), None)


def launch_edge_app(edge_exe: str, url: str, user_data_dir: str):
    cmd = [
        edge_exe,
        f"--app={url}",
        "--window-size=1440,920",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=TranslateUI",
    ]
    log_msg(f"Edge launch cmd: {' '.join(cmd)}")
    creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    proc = subprocess.Popen(cmd, creationflags=creation_flags)
    log_msg(f"Edge process PID: {proc.pid}")
    return proc


def monitor_edge_process(proc, user_data_dir: str) -> None:
    time.sleep(2)
    exit_code = proc.poll()
    if exit_code is None:
        log_msg("Edge running as independent process, waiting for exit...")
        proc.wait()
        log_msg(f"Edge process exited with code: {proc.returncode}")
        return

    log_msg(f"Edge process exited immediately (code={exit_code}). Monitoring via lockfile...")
    lock_file = Path(user_data_dir) / "lockfile"
    for _ in range(100):
        if lock_file.exists():
            break
        time.sleep(0.1)

    if lock_file.exists():
        log_msg("Lockfile found, monitoring Edge session via lockfile...")
        while lock_file.exists():
            try:
                test_path = lock_file.parent / "lockfile_test"
                lock_file.rename(test_path)
                test_path.rename(lock_file)
                log_msg("Lockfile no longer locked, Edge session ended.")
                break
            except (PermissionError, OSError):
                pass
            time.sleep(1)
        log_msg("Edge session ended (lockfile monitoring).")
    else:
        log_msg("No lockfile found. Falling back to keep-alive loop.")
        keep_alive_loop()


def keep_alive_loop() -> None:
    log_msg("Entering keep-alive loop (press Ctrl+C or close the process to exit)...")
    try:
        while True:
            time.sleep(2)
    except (KeyboardInterrupt, SystemExit):
        log_msg("Keep-alive loop interrupted.")


def main() -> None:
    try:
        host = "127.0.0.1"
        port = find_free_port()
        log_msg(f"Initializing app on {host}:{port}...")
        app = create_desktop_app(host=host, port=port)

        server_thread = threading.Thread(target=run_server, args=(app, host, port), daemon=True)
        server_thread.start()

        url = f"http://{host}:{port}"
        ready = wait_for_server(host, port)
        log_msg(f"Server ready state: {ready}, URL: {url}")

        if not ready:
            log_msg("ERROR: Server failed to start within timeout. Exiting.")
            return

        edge_exe = find_edge()
        if edge_exe:
            user_data_dir = str(APP_DIR / "edge_app_data")
            log_msg(f"Using Edge user-data-dir: {user_data_dir}")
            proc = launch_edge_app(edge_exe, url, user_data_dir)
            monitor_edge_process(proc, user_data_dir)
        else:
            import webbrowser
            log_msg(f"Edge not found, fallback to default browser: {url}")
            webbrowser.open(url)
            keep_alive_loop()

        log_msg("Application shutting down.")
    except Exception as fatal:
        import traceback
        log_msg(f"FATAL ERROR in main: {fatal}\n{traceback.format_exc()}")


if __name__ == "__main__":
    main()
