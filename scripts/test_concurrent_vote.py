"""并发投票验证：同一用户对同一问题并发投票 10 次，只允许成功 1 次。

用法：python scripts/test_concurrent_vote.py
退出码 0 表示通过。
"""
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import command_service as cmd  # noqa: E402
from db import get_mysql, mysql_cursor  # noqa: E402

THREADS = 10


def pick_question():
    with mysql_cursor() as cur:
        cur.execute("SELECT id, upvotes FROM questions WHERE status = 1 ORDER BY id LIMIT 1")
        row = cur.fetchone()
    if not row:
        raise SystemExit("数据库中没有问题，请先运行 scripts/init_test_data.py")
    return row["id"], row["upvotes"]


def main():
    question_id, before_up = pick_question()
    nickname = f"并发测试_{int(time.time())}"
    results = {"ok": 0, "dup": 0, "err": 0}
    lock = threading.Lock()
    barrier = threading.Barrier(THREADS)

    def worker():
        barrier.wait()  # 尽量同时发起
        try:
            cmd.vote(nickname, "question", question_id, 1)
            with lock:
                results["ok"] += 1
        except cmd.AlreadyVoted:
            with lock:
                results["dup"] += 1
        except Exception as exc:
            with lock:
                results["err"] += 1
                print("  非预期异常:", type(exc).__name__, exc)

    threads = [threading.Thread(target=worker) for _ in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    conn = get_mysql()
    with conn.cursor() as cur:
        cur.execute("SELECT upvotes FROM questions WHERE id = %s", (question_id,))
        after_up = cur.fetchone()["upvotes"]
        cur.execute(
            "SELECT COUNT(*) AS c FROM votes v JOIN users u ON u.id = v.user_id "
            "WHERE u.nickname = %s AND v.target_type = 'question' AND v.target_id = %s",
            (nickname, question_id),
        )
        vote_rows = cur.fetchone()["c"]
    conn.close()

    print("=" * 46)
    print(f"问题 id={question_id}，并发线程数={THREADS}")
    print(f"成功={results['ok']}  唯一键冲突={results['dup']}  其他异常={results['err']}")
    print(f"投票流水行数={vote_rows}（应为 1）")
    print(f"问题赞数：{before_up} -> {after_up}（应 +1）")
    passed = (
        results["ok"] == 1
        and results["err"] == 0
        and vote_rows == 1
        and after_up == before_up + 1
    )
    print("结论：", "通过 ✅" if passed else "未通过 ❌")
    print("=" * 46)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
