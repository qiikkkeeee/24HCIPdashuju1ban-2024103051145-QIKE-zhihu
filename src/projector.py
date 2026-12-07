"""投影器：消费 events 事件表，把 MySQL 权威数据重算成 MongoDB 宽文档。

幂等策略：以问题 id 作为宽文档 _id，每次事件都“整文档重建 + 覆盖写入”，
重复投递同一事件结果不变；事件按 id 升序处理，同一问题的事件天然有序。
"""
import datetime

from pymongo import UpdateOne

import config
from db import get_mongo, mysql_cursor

QUESTIONS = "questions_doc"
TAG_STATS = "tag_stats"
CHECKPOINT = "projection_checkpoint"

MAX_RETRY = 5


def hot_score(upvotes, downvotes, answer_count, created_at, now=None):
    """热度分 = (赞 - 踩 + 2×回答数) / (发布小时数 + 2)^1.5，越低龄越热。"""
    now = now or datetime.datetime.now()
    if isinstance(created_at, str):
        created_at = datetime.datetime.fromisoformat(created_at)
    age_hours = max(int((now - created_at).total_seconds() // 3600), 0)
    return round(
        (upvotes - downvotes + 2 * answer_count) / ((age_hours + 2) ** 1.5), 6
    )


def build_question_doc(question_id, cur=None):
    """从 MySQL 重算单个问题宽文档；问题不存在时返回 None。"""
    if cur is None:
        with mysql_cursor() as own_cur:
            return build_question_doc(question_id, own_cur)

    cur.execute(
        "SELECT q.id, q.title, q.content, q.tags, q.answer_count, q.upvotes, "
        "       q.downvotes, q.created_at, q.updated_at, u.nickname AS author "
        "FROM questions q JOIN users u ON u.id = q.author_id "
        "WHERE q.id = %s AND q.status = 1",
        (question_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None

    cur.execute(
        "SELECT a.id, a.content, a.upvotes, a.downvotes, a.created_at, "
        "       u.nickname AS author "
        "FROM answers a JOIN users u ON u.id = a.author_id "
        "WHERE a.question_id = %s "
        "ORDER BY a.upvotes DESC, a.id ASC LIMIT %s",
        (question_id, config.TOP_ANSWERS),
    )
    answers = cur.fetchall()

    tags = [t for t in (row["tags"] or "").split(",") if t]
    summary = (row["content"] or "").strip().replace("\n", " ")[:120]

    doc = {
        "_id": int(row["id"]),
        "title": row["title"],
        "summary": summary,
        "content": row["content"],
        "author": row["author"],
        "tags": tags,
        "answer_count": row["answer_count"],
        "upvotes": row["upvotes"],
        "downvotes": row["downvotes"],
        "hot_score": hot_score(
            row["upvotes"], row["downvotes"], row["answer_count"], row["created_at"]
        ),
        "top_answers": [
            {
                "answer_id": int(a["id"]),
                "content": a["content"],
                "author": a["author"],
                "upvotes": a["upvotes"],
                "downvotes": a["downvotes"],
                "created_at": a["created_at"],
            }
            for a in answers
        ],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    return doc


def _refresh_tag_stats(tags, db=None):
    """按标签重算问题数与热度合计（标签榜数据）。"""
    if not tags:
        return
    if db is None:
        db = get_mongo()
    ops = []
    with mysql_cursor() as cur:
        for tag in tags:
            cur.execute(
                "SELECT COUNT(*) AS cnt, "
                "       COALESCE(SUM((upvotes - downvotes + 2 * answer_count) / "
                "       POWER(TIMESTAMPDIFF(HOUR, created_at, NOW()) + 2, 1.5)), 0) AS score "
                "FROM questions WHERE status = 1 AND FIND_IN_SET(%s, tags)",
                (tag,),
            )
            row = cur.fetchone()
            ops.append(
                UpdateOne(
                    {"_id": tag},
                    {
                        "$set": {
                            "question_count": row["cnt"],
                            "hot_score": round(float(row["score"] or 0), 4),
                        }
                    },
                    upsert=True,
                )
            )
    if ops:
        db[TAG_STATS].bulk_write(ops, ordered=False)


def project_question(question_id, cur=None):
    """重建并覆盖写入单个问题宽文档（幂等）。"""
    db = get_mongo()
    doc = build_question_doc(question_id, cur)
    if doc is None:
        db[QUESTIONS].delete_one({"_id": int(question_id)})
        return
    db[QUESTIONS].replace_one({"_id": doc["_id"]}, doc, upsert=True)
    _refresh_tag_stats(doc["tags"], db)


def _mark_event(event_id, ok, retry_count):
    with mysql_cursor() as cur:
        if ok:
            cur.execute(
                "UPDATE events SET status = 1, processed_at = NOW() WHERE id = %s",
                (event_id,),
            )
        else:
            new_retry = retry_count + 1
            status = 2 if new_retry >= MAX_RETRY else 0
            cur.execute(
                "UPDATE events SET retry_count = %s, status = %s WHERE id = %s",
                (new_retry, status, event_id),
            )


def _save_checkpoint(last_event_id):
    get_mongo()[CHECKPOINT].update_one(
        {"_id": "default"},
        {"$set": {"last_event_id": int(last_event_id), "updated_at": datetime.datetime.now()}},
        upsert=True,
    )


def process_pending(limit=100):
    """处理一批待投递事件，返回 (处理条数, 失败条数)。"""
    with mysql_cursor() as cur:
        cur.execute(
            "SELECT id, aggregate_id, event_type, retry_count FROM events "
            "WHERE status = 0 ORDER BY id ASC LIMIT %s",
            (limit,),
        )
        events = cur.fetchall()

    if not events:
        return 0, 0

    processed = failed = 0
    last_id = None
    for event in events:
        event_id = event["id"]
        try:
            if event["aggregate_id"]:
                project_question(event["aggregate_id"])
            _mark_event(event_id, True, event["retry_count"])
            processed += 1
        except Exception as exc:  # 失败留待重试，超过上限标记失败
            print(f"[projector] 事件 {event_id} 处理失败: {exc}")
            _mark_event(event_id, False, event["retry_count"])
            failed += 1
        last_id = event_id

    if last_id is not None:
        _save_checkpoint(last_id)
    return processed, failed
