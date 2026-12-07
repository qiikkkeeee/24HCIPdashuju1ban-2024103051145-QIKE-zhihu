"""查询侧（读模型）：首页、详情、检索、展开全部回答。

读路径只读 MongoDB 宽文档；只有“展开全部回答”才回源 MySQL 分页。
"""
import math
import re

from db import get_mongo, mysql_cursor

QUESTIONS = "questions_doc"


def _serialize(doc):
    if doc is None:
        return None
    out = dict(doc)
    if "_id" in out:
        out["_id"] = int(out["_id"])
    for key in ("created_at", "updated_at"):
        if out.get(key) is not None and hasattr(out[key], "isoformat"):
            out[key] = out[key].isoformat(sep=" ", timespec="seconds")
    for answer in out.get("top_answers", []):
        value = answer.get("created_at")
        if value is not None and hasattr(value, "isoformat"):
            answer["created_at"] = value.isoformat(sep=" ", timespec="seconds")
    return out


def list_questions(page=1, size=20, keyword=None):
    """首页：热度降序分页；有关键词时按文本相关度排序。"""
    page = max(int(page), 1)
    size = min(max(int(size), 1), 100)
    skip = (page - 1) * size
    db = get_mongo()
    coll = db[QUESTIONS]

    if keyword:
        keyword = keyword.strip()
        query = {"$text": {"$search": keyword}}
        total = coll.count_documents(query)
        if total:
            # 命中文本索引：按相关度排序，热度兜底
            cursor = (
                coll.find(query, {"content": 0, "score": {"$meta": "textScore"}})
                .sort([("score", {"$meta": "textScore"}), ("hot_score", -1)])
                .skip(skip)
                .limit(size)
            )
        else:
            # 社区版文本索引对中文分词支持有限，未命中时回退子串匹配
            pattern = re.escape(keyword)
            query = {
                "$or": [
                    {"title": {"$regex": pattern, "$options": "i"}},
                    {"summary": {"$regex": pattern, "$options": "i"}},
                ]
            }
            total = coll.count_documents(query)
            cursor = (
                coll.find(query, {"content": 0})
                .sort([("hot_score", -1), ("_id", -1)])
                .skip(skip)
                .limit(size)
            )
    else:
        total = coll.count_documents({})
        cursor = coll.find({}, {"content": 0}).sort([("hot_score", -1), ("_id", -1)]).skip(skip).limit(size)

    items = [_serialize(doc) for doc in cursor]
    return {
        "items": items,
        "total": total,
        "page": page,
        "size": size,
        "pages": int(math.ceil(total / size)) if total else 0,
        "keyword": keyword or "",
    }


def get_question(question_id):
    """详情：直接读宽文档（内含前 5 条高票回答摘要）。"""
    doc = get_mongo()[QUESTIONS].find_one({"_id": int(question_id)})
    return _serialize(doc)


def list_answers(question_id, page=1, size=20):
    """展开全部回答：回源权威库 MySQL，按赞数降序分页。"""
    page = max(int(page), 1)
    size = min(max(int(size), 1), 100)
    skip = (page - 1) * size

    with mysql_cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS total FROM answers WHERE question_id = %s",
            (question_id,),
        )
        total = cur.fetchone()["total"]
        cur.execute(
            "SELECT a.id, a.content, a.upvotes, a.downvotes, a.created_at, "
            "       u.nickname AS author "
            "FROM answers a JOIN users u ON u.id = a.author_id "
            "WHERE a.question_id = %s "
            "ORDER BY a.upvotes DESC, a.id ASC LIMIT %s OFFSET %s",
            (question_id, size, skip),
        )
        rows = cur.fetchall()

    for row in rows:
        if hasattr(row.get("created_at"), "isoformat"):
            row["created_at"] = row["created_at"].isoformat(sep=" ", timespec="seconds")

    return {
        "items": rows,
        "total": total,
        "page": page,
        "size": size,
        "pages": int(math.ceil(total / size)) if total else 0,
    }


def get_vote_state(nickname, target_type, target_ids):
    """用户自己的投票状态以权威库 votes 为准（读模型不存个人投票状态）。"""
    if not nickname or not target_ids:
        return {}
    ids = [int(i) for i in target_ids]
    placeholders = ",".join(["%s"] * len(ids))
    with mysql_cursor() as cur:
        cur.execute(
            f"SELECT target_id, direction FROM votes v "
            f"JOIN users u ON u.id = v.user_id "
            f"WHERE u.nickname = %s AND v.target_type = %s "
            f"AND v.target_id IN ({placeholders})",
            tuple([nickname, target_type] + ids),
        )
        rows = cur.fetchall()
    return {str(row["target_id"]): row["direction"] for row in rows}
