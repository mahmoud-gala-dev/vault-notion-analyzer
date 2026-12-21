#!/usr/bin/env python3
"""نقطة تشغيل أداة تحليل ملفات المشروع من Obsidian و Notion.

الاستخدام السريع:
    python3 analyze.py --config config.json --project med-cmms --dry-run
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from analyzer.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
