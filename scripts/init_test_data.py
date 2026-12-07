"""生成测试数据（直接写 MySQL 权威库，再用 rebuild 投影到 MongoDB）。

用法：
    python scripts/init_test_data.py --questions 1000 --answers 3 --users 50
    python scripts/init_test_data.py --questions 10000 --answers 2 --users 80 --rebuild
"""
import argparse
import datetime
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from db import get_mysql  # noqa: E402

TOPICS = ["MongoDB", "MySQL", "Redis", "Python", "Flask", "索引", "事务", "CQRS", "缓存", "分布式"]
SUFFIX = ["怎么理解", "如何优化", "有哪些坑", "最佳实践", "面试常问", "原理是什么", "性能对比", "怎么选型"]
TAGS = ["数据库", "后端", "架构", "Python", "NoSQL", "性能优化"]
ANSWER_TEXT = (
    "这是一个自动生成的测试回答。核心思路是先看权威库的约束，再考虑读模型如何加速："
    "写侧保证不重不漂，读侧用反规范化宽文档换取一次查询出结果。"
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", type=int, default=1000)
    parser.add_argument("--answers", type=int, default=3, help="每个问题的回答数")
    parser.add_argument("--users", type=int, default=50)
    parser.add_argument("--rebuild", action="store_true", help="生成后立即重建读模型")
    args = parser.parse_args()

    random.seed(42)
    conn = get_mysql()
    conn.autocommit(False)
    cur = conn.cursor()

    # 用户
    nicknames = [f"测试用户{i:03d}" for i in range(1, args.users + 1)]
    cur.executemany(
        "INSERT IGNORE INTO users (nickname) VALUES (%s)", [(n,) for n in nicknames]
    )
    cur.execute("SELECT id FROM users")
    user_ids = [r["id"] for r in cur.fetchall()]

    now = datetime.datetime.now()
    questions = []
    for i in range(1, args.questions + 1):
        topic = random.choice(TOPICS)
        title = f"测试问题{i}：{topic}{random.choice(SUFFIX)}"
        content = (
            f"这是第 {i} 个测试问题的描述，主题是 {topic}。"
            "用于验证首页热度排序、关键词检索与分页是否正确。"
        )
        created = now - datetime.timedelta(
            days=random.randint(0, 30), hours=random.randint(0, 23)
        )
        tags = ",".join(random.sample(TAGS, random.randint(1, 3)))
        questions.append(
            (
                title,
                content,
                random.choice(user_ids),
                tags,
                args.answers,
                random.randint(0, 60),
                random.randint(0, 8),
                created,
            )
        )

    cur.executemany(
        "INSERT INTO questions "
        "(title, content, author_id, tags, answer_count, upvotes, downvotes, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        questions,
    )
    conn.commit()
    print(f"[init] 已插入 {len(questions)} 个问题、{len(nicknames)} 个用户")

    # 回答（按问题批量插入）
    cur.execute("SELECT id FROM questions ORDER BY id")
    qids = [r["id"] for r in cur.fetchall()]
    total_answers = 0
    batch = []
    for qid in qids:
        for _ in range(args.answers):
            batch.append(
                (
                    qid,
                    ANSWER_TEXT + f"（问题 {qid}）",
                    random.choice(user_ids),
                    random.randint(0, 30),
                    random.randint(0, 5),
                    now - datetime.timedelta(days=random.randint(0, 30)),
                )
            )
            total_answers += 1
        if len(batch) >= 2000:
            cur.executemany(
                "INSERT INTO answers "
                "(question_id, content, author_id, upvotes, downvotes, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                batch,
            )
            batch = []
    if batch:
        cur.executemany(
            "INSERT INTO answers "
            "(question_id, content, author_id, upvotes, downvotes, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            batch,
        )
    conn.commit()
    cur.close()
    conn.close()
    print(f"[init] 已插入 {total_answers} 条回答")

    if args.rebuild:
        import rebuild

        rebuild.rebuild()
        rebuild.print_reconcile()
    else:
        print("[init] 下一步执行：python src/rebuild.py  （全量重建读模型）")


if __name__ == "__main__":
    main()
