"""全量重建读模型：从 MySQL 权威库重算 MongoDB，并输出两库计数对账。

用法：
    python src/rebuild.py           # 重建 + 对账
    python src/rebuild.py --check   # 只对账，不重建

重建后计数差异必须为 0，否则退出码为 1。
"""
import sys

from db import get_mongo, mysql_cursor
import projector

QUESTIONS = projector.QUESTIONS
TAG_STATS = projector.TAG_STATS
CHECKPOINT = projector.CHECKPOINT
BATCH = 500


def mysql_summary():
    with mysql_cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(answer_count), 0) AS answers, "
            "       COALESCE(SUM(upvotes), 0) AS upvotes, COALESCE(SUM(downvotes), 0) AS downvotes "
            "FROM questions WHERE status = 1"
        )
        row = cur.fetchone()
        cur.execute("SELECT COUNT(*) AS pending FROM events WHERE status = 0")
        row["pending_events"] = cur.fetchone()["pending"]
    return row


def mongo_summary():
    coll = get_mongo()[QUESTIONS]
    agg = list(
        coll.aggregate(
            [
                {
                    "$group": {
                        "_id": None,
                        "total": {"$sum": 1},
                        "answers": {"$sum": "$answer_count"},
                        "upvotes": {"$sum": "$upvotes"},
                        "downvotes": {"$sum": "$downvotes"},
                    }
                }
            ]
        )
    )
    data = agg[0] if agg else {"total": 0, "answers": 0, "upvotes": 0, "downvotes": 0}
    data.pop("_id", None)
    return data


def print_reconcile():
    my = mysql_summary()
    mg = mongo_summary()
    print("=" * 52)
    print(f"{'指标':<12}{'MySQL':>12}{'MongoDB':>12}{'差异':>12}")
    ok = True
    for key, label in (
        ("total", "问题总数"),
        ("answers", "回答总数"),
        ("upvotes", "总赞数"),
        ("downvotes", "总踩数"),
    ):
        diff = int(mg.get(key, 0)) - int(my.get(key, 0))
        if diff != 0:
            ok = False
        print(f"{label:<12}{my[key]:>12}{int(mg.get(key, 0)):>12}{diff:>12}")
    print(f"待投影事件数：{my['pending_events']}")
    print("对账结果：一致" if ok else "对账结果：存在差异")
    print("=" * 52)
    return ok, my["pending_events"]


def rebuild():
    db = get_mongo()
    db[QUESTIONS].drop()
    db[TAG_STATS].drop()
    db[QUESTIONS].create_index([("title", "text"), ("summary", "text")], name="idx_text")
    db[QUESTIONS].create_index([("hot_score", -1)], name="idx_hot")
    db[QUESTIONS].create_index([("tags", 1)], name="idx_tags")

    with mysql_cursor() as cur:
        cur.execute("SELECT id FROM questions WHERE status = 1 ORDER BY id ASC")
        ids = [r["id"] for r in cur.fetchall()]

        docs, tags = [], set()
        for i, qid in enumerate(ids, 1):
            doc = projector.build_question_doc(qid, cur)
            if doc:
                docs.append(doc)
                tags.update(doc["tags"])
            if len(docs) >= BATCH:
                db[QUESTIONS].insert_many(docs, ordered=False)
                docs = []
            if i % 2000 == 0:
                print(f"[rebuild] 已重建 {i}/{len(ids)}")
        if docs:
            db[QUESTIONS].insert_many(docs, ordered=False)

    # 标签榜全量重算
    projector._refresh_tag_stats(sorted(tags), db)

    # 断点重置为当前最大事件号，避免重复消费历史事件
    with mysql_cursor() as cur:
        cur.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM events")
        max_id = cur.fetchone()["max_id"]
    db[CHECKPOINT].update_one(
        {"_id": "default"},
        {"$set": {"last_event_id": int(max_id)}},
        upsert=True,
    )
    print(f"[rebuild] 完成，共 {len(ids)} 个问题，断点置为事件 {max_id}")


def main():
    if "--check" not in sys.argv:
        rebuild()
    ok, pending = print_reconcile()
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
