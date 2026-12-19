"""Portable launcher. Runs locally unless --lan is expressly selected."""

import hashlib
import ipaddress
import json
import os
import secrets
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent


def alert(message):
    """Show a startup problem even when running without a console window."""
    if "--background" in sys.argv:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, "新能源检查工作台", 0x10)
            return
        except Exception:
            pass
    print(message)


def log_path():
    pointer = HERE / "data-location.json"
    default = json.loads(pointer.read_text("utf8"))["directory"] if pointer.exists() else HERE / "data"
    data = Path(os.getenv("INSPECT_DATA", default)).resolve()
    return data / "logs" / "server.log"


def start_log():
    """Redirect output of the windowless background process to a log file."""
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 2 * 1024 * 1024:
        old = path.with_name("server.old.log")
        old.unlink(missing_ok=True)
        path.replace(old)
    stream = open(path, "a", encoding="utf-8", buffering=1)
    stream.write("\n===== " + time.strftime("%Y-%m-%d %H:%M:%S") + " 启动 =====\n")
    sys.stdout = sys.stderr = stream
    return stream


def configure():
    file = HERE / "备份目录.txt"
    if file.exists():
        path = file.read_text(encoding="utf-8-sig").strip().strip('"')
        if path and "INSPECT_BACKUP" not in os.environ:
            if not Path(path).is_absolute():
                raise ValueError(
                    "备份目录.txt 需要填写绝对路径，例如 E:\\巡检照片，或清空内容使用默认位置。"
                )
            os.environ["INSPECT_BACKUP"] = path


def verify():
    from storage import BACKUP, DATA, connect, paths, rows

    if not (DATA / "work" / "records.db").exists():
        print("暂无正式台账。")
        return
    print("正在校验正式空间照片，备份目录为", BACKUP)
    with connect("work") as (db, _):
        pictures = rows(db, "SELECT path,digest FROM photos")
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='recycle'").fetchone():
            for row in db.execute("SELECT payload FROM recycle"):
                pictures.extend(json.loads(row[0]).get("photos", []))
    copied = failed = 0
    for p in pictures:
        a, b = paths("work", p["path"])
        try:

            def valid(path):
                return (
                    path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == p["digest"]
                )

            aa = valid(a)
            bb = valid(b)
            if aa and bb:
                continue
            if not aa and not bb:
                raise ValueError("两份均缺失或校验未通过，请从历史备份找回")
            source, dest = (a, b) if aa else (b, a)
            if dest.exists():
                raise ValueError("已存在异常文件，请手动移开再重试")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as f:
                f.write(source.read_bytes())
            if not valid(dest):
                raise ValueError("复制校验未通过")
            copied += 1
        except Exception as e:
            failed += 1
            print("未修复", p["path"], str(e))
    print(f"共 {len(pictures)} 张，补齐 {copied} 个文件，仍需处理 {failed} 张。")
    if failed:
        sys.exit(1)


def probe(host, port):
    """True: 新能源检查工作台已在运行；False: 端口空闲；None: 端口被其他程序占用。"""
    try:
        with socket.create_connection((host, port), timeout=0.6):
            pass
    except OSError:
        return False
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/ping", timeout=2) as r:
            return json.loads(r.read().decode()).get("ok") is True
    except Exception:
        return None


def stop():
    host = "127.0.0.1"
    port = int(os.getenv("INSPECT_PORT", "3000"))
    state = probe(host, port)
    if state is False:
        print("新能源检查工作台服务当前没有运行。")
        return 0
    if state is None:
        print(f"端口 {port} 上运行的不是新能源检查工作台（或无法访问），没有执行停止。")
        return 1
    req = urllib.request.Request(
        f"http://{host}:{port}/api/shutdown",
        b"{}",
        {"X-Inspect": "1", "Content-Type": "application/json"},
    )
    key = os.getenv("INSPECT_KEY", "")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            r.read()
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode()).get("detail", "")
        except Exception:
            detail = ""
        print("未能停止服务：", detail or f"HTTP {e.code}")
        if e.code == 409:
            print("服务可能是旧版本或直接用脚本启动，请先关闭原来的启动窗口再试。")
        return 1
    except Exception as e:
        print("未能停止服务：", e)
        return 1
    for _ in range(60):
        if probe(host, port) is False:
            print("新能源检查工作台服务已停止，数据已保存。")
            return 0
        time.sleep(0.2)
    print("已发送停止指令，但服务尚未退出，请稍候再执行一次停止。")
    return 1


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "InspectTong"


def autostart(action):
    import winreg

    exe = HERE / "runtime" / "pythonw.exe"
    script = HERE / "start.py"
    cmd = f'"{exe}" -X utf8 "{script}" --background --no-browser'
    if action == "on":
        if not exe.exists():
            print("未找到 runtime\\pythonw.exe，程序目录不完整。")
            return 1
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, cmd)
        print("已设置开机自动启动。下次登录 Windows 后，新能源检查工作台会在后台自动运行，不弹出窗口。")
        print("平时打开页面请访问 http://127.0.0.1:3000/ ，或双击“打开新能源检查工作台.url”。")
        return 0
    if action == "off":
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, RUN_NAME)
            print("已取消开机自动启动。")
        except FileNotFoundError:
            print("当前没有设置开机自动启动。")
        return 0
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_QUERY_VALUE) as k:
            winreg.QueryValueEx(k, RUN_NAME)
        print("开机自动启动：已开启")
    except FileNotFoundError:
        print("开机自动启动：未开启")
    return 0


def run(background=False, no_browser=False):
    local = "127.0.0.1"
    host = local
    port = int(os.getenv("INSPECT_PORT", "3000"))
    if "--lan" in sys.argv:
        print(
            "手机模式仅适用于可信专用局域网，HTTP 传输不加密。不要在公共 Wi-Fi 使用，不要向公网映射端口。"
        )
        if input("确认使用手机模式请输入 Y 并回车：").lower() != "y":
            return 1
        ips = sorted(
            {
                addr[4][0]
                for addr in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
                if ipaddress.ip_address(addr[4][0]).is_private
                and not ipaddress.ip_address(addr[4][0]).is_loopback
            }
        )
        if not ips:
            print("未找到内网地址，请确认电脑和手机连接同一专用网络。")
            return 1
        for j, ip in enumerate(ips):
            print(j + 1, ip)
        choice = int(input("选择内网地址序号，默认 1：") or "1") if len(ips) > 1 else 1
        host = ips[choice - 1]
        if not os.environ.get("INSPECT_KEY"):
            key = secrets.token_urlsafe(12)
            os.environ["INSPECT_KEY"] = key
            print("本次临时访问密钥（重启后失效）", key)
        else:
            print("请使用已配置的访问密钥。")

    target = f"http://{host}:{port}/"
    state = probe(host, port)
    if state is True:
        print("新能源检查工作台已经在运行：", target)
        if not no_browser:
            webbrowser.open(target)
        return 0
    if state is None:
        alert(
            f"端口 {port} 已被其他程序占用，新能源检查工作台无法启动。\n"
            "请关闭占用该端口的程序后再试，或设置环境变量 INSPECT_PORT 换一个端口。"
        )
        return 1

    import uvicorn

    import app as app_module
    from storage import BACKUP, DATA

    print("请在浏览器打开", target)
    print("数据目录", DATA)
    print("照片副本目录", BACKUP)
    if not background:
        print("运行时请保持此窗口打开。按 Ctrl+C 停止服务。")

    def open_page():
        for _ in range(120):
            try:
                with socket.create_connection((host, port), timeout=0.3):
                    if not no_browser:
                        webbrowser.open(target)
                    return
            except OSError:
                time.sleep(0.2)

    threading.Thread(target=open_page, daemon=True).start()
    # Keep idle browser connections open longer than the browser does, so a click after a
    # pause never lands on a connection the server is closing at that exact moment.
    config = uvicorn.Config(
        app_module.app,
        host=host,
        port=port,
        access_log=False,
        timeout_keep_alive=350,
    )
    server = uvicorn.Server(config)
    app_module.STATE["server"] = server
    try:
        server.run()
    finally:
        app_module.STATE["server"] = None
    return 0


def main():
    background = "--background" in sys.argv
    no_browser = "--no-browser" in sys.argv
    args = sys.argv[1:]
    if background:
        start_log()
    configure()
    if "--stop" in args:
        return stop()
    if "--autostart" in args:
        i = args.index("--autostart")
        return autostart(args[i + 1] if i + 1 < len(args) else "status")
    if "--verify" in args:
        verify()
        return 0
    return run(background, no_browser)


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit:
        raise
    except Exception:
        detail = traceback.format_exc()
        print(detail)
        if "--background" in sys.argv:
            alert(
                "新能源检查工作台启动失败，未能正常运行。\n"
                + detail.strip().splitlines()[-1]
                + "\n详细日志："
                + str(log_path())
            )
        sys.exit(1)
    sys.exit(code or 0)

