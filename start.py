"""Portable launcher. Runs locally unless --lan is expressly selected."""

import hashlib
import ipaddress
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path


def configure():
    file = Path(__file__).resolve().parent / "备份目录.txt"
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


def run():
    local = "127.0.0.1"
    host = local
    port = int(os.getenv("INSPECT_PORT", "3000"))
    if "--lan" in sys.argv:
        print(
            "手机模式仅适用于可信专用局域网，HTTP 传输不加密。不要在公共 Wi-Fi 使用，不要向公网映射端口。"
        )
        if input("确认使用手机模式请输入 Y 并回车：").lower() != "y":
            return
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
            return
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
    import webbrowser

    import uvicorn

    from app import app
    from storage import BACKUP, DATA

    target = f"http://{host}:{port}/"
    print("请在浏览器打开", target)
    print("数据目录", DATA)
    print("照片副本目录", BACKUP)
    print("运行时请保持此窗口打开。按 Ctrl+C 停止服务。")

    def open_page():
        for _ in range(60):
            try:
                with socket.create_connection((host, port), timeout=0.3):
                    webbrowser.open(target)
                    return
            except OSError:
                time.sleep(0.2)

    with socket.socket() as check:
        try:
            check.bind((host, port))
        except OSError:
            print("地址或端口不可用，请检查是否已经启动巡检通，或修改 INSPECT_PORT。")
            return
    threading.Thread(target=open_page, daemon=True).start()
    uvicorn.run(app, host=host, port=port, access_log=False)


if __name__ == "__main__":
    configure()
    if "--verify" in sys.argv:
        verify()
    else:
        run()
