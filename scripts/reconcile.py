"""两库计数对账：输出 MySQL 与 MongoDB 的问题数、回答数、赞踩数差异。

用法：python scripts/reconcile.py
差异不为 0 时退出码为 1。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import rebuild  # noqa: E402

if __name__ == "__main__":
    ok, _ = rebuild.print_reconcile()
    sys.exit(0 if ok else 1)
