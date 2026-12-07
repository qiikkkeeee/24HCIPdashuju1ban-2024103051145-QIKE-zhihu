"""性能测试：首页读模型 P95、投影可见延迟。

用法：
    python scripts/bench.py            # 默认 200 次首页查询 + 5 次投影延迟采样
    python scripts/bench.py --n 500
"""
import argparse
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import command_service as cmd  # noqa: E402
import query_service as qry  # noqa: E402
from app import app  # noqa: E402
from db import get_mongo, get_mysql  # noqa: E402


def p95(values):
    values = sorted(values)
    idx = min(int(len(values) * 0.95), len(values) - 1)
    return values[idx]


def bench_home(n):
    client = app.test_client()
    # 预热
    for _ in range(5):
        client.get("/api/questions?page=1&size=20")
    costs = []
    for _ in range(n):
        start = time.perf_counter()
        resp = client.get("/api/questions?page=1&size=20")
        costs.append((time.perf_counter() - start) * 1000)
        assert resp.status_code == 200, resp.status_code
    print("=" * 50)
    print(f"首页读模型查询 {n} 次（每页 20 条）")
    print(f"  P50 = {statistics.median(costs):.2f} ms")
    print(f"  P95 = {p95(costs):.2f} ms")
    print(f"  最大 = {max(costs):.2f} ms")
    print("=" * 50)


def bench_projection(samples=5):
    coll = get_mongo()[qry.QUESTIONS]
    latencies = []
    created = []
    for i in range(samples):
        title = f"投影延迟测试_{int(time.time() * 1000)}_{i}"
        result = cmd.create_question("性能测试员", title, "测试投影延迟", "测试")
        qid = result["question_id"]
        created.append((qid, title))
        start = time.perf_counter()
        while time.perf_counter() - start < 5:
            if coll.find_one({"_id": qid}):
                break
            time.sleep(0.02)
        latencies.append((time.perf_counter() - start) * 1000)

    print(f"投影可见延迟采样 {samples} 次（需 worker 正在运行）")
    print(f"  P50 = {statistics.median(latencies):.0f} ms")
    print(f"  P95 = {p95(latencies):.0f} ms")
    print(f"  最大 = {max(latencies):.0f} ms")

    # 清理测试数据
    conn = get_mysql()
    with conn.cursor() as cur:
        for qid, title in created:
            cur.execute("DELETE FROM questions WHERE id = %s", (qid,))
            cur.execute(
                "DELETE FROM events WHERE aggregate_id = %s", (qid,)
            )
    conn.commit()
    conn.close()
    for qid, _ in created:
        coll.delete_one({"_id": qid})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=200)
    parser.add_argument("--no-projection", action="store_true")
    args = parser.parse_args()

    bench_home(args.n)
    if not args.no_projection:
        bench_projection()


if __name__ == "__main__":
    main()
