#!/usr/bin/env python3
"""تشغيل واجهة تحليل المشاريع (محلي بس).

    python3 app.py

بيفتح http://127.0.0.1:8765 في المتصفح. السيرفر بيسمع على 127.0.0.1 فقط،
فمش متاح لأي جهاز تاني على الشبكة.
"""
import argparse
import sys
import threading
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from analyzer import __version__
from analyzer.gui.server import create_server
from analyzer.gui.store import Store, app_dir

BANNER = """
┌────────────────────────────────────────────────────────────┐
│  محلل المشاريع — Obsidian + Notion بالذكاء الاصطناعي        │
└────────────────────────────────────────────────────────────┘
"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="واجهة تحليل ملفات المشروع (محلية).")
    parser.add_argument("--port", type=int, default=8765, help="البورت (افتراضي 8765)")
    parser.add_argument("--no-browser", action="store_true", help="متفتحش المتصفح تلقائيًا")
    parser.add_argument("--data-dir", help="فولدر الإعدادات والمفاتيح (افتراضي ~/.vault-notion-analyzer)")
    parser.add_argument("--version", action="version", version=f"vault-notion-analyzer {__version__}")
    args = parser.parse_args(argv)

    store = Store(Path(args.data_dir).expanduser() / "settings.json") if args.data_dir else Store()
    try:
        server, _app = create_server("127.0.0.1", args.port, store)
    except OSError as exc:
        print(f"مش قادر أفتح البورت {args.port}: {exc}")
        print("جرّب بورت تاني: python3 app.py --port 8766")
        return 1

    url = f"http://127.0.0.1:{args.port}/"
    print(BANNER)
    print(f"  شغال على: {url}")
    print(f"  الإعدادات والمفاتيح: {store.path}")
    print("  اقفل بـCtrl+C")
    print("")

    if not args.no_browser:
        threading.Timer(0.7, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nاتقفل.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
