"""命令侧（写模型）：提问、回答、投票、取消投票。

所有“判断 + 写入”都在同一个 MySQL 事务内完成：
  - 一人一票由 votes 表的联合唯一约束兜底，不依赖“先查再插”；
  - 计数与投票流水同事务更新，避免计数漂移；
  - 每个业务写操作同时写入 events 事件表（Outbox），供投影器同步到读模型。
"""
import json

import pymysql

from db import transaction

MAX_TITLE = 80
MAX_NICKNAME = 32
MAX_TAGS = 5


class CommandError(Exception):
    status_code = 400


class ValidationError(CommandError):
    status_code = 400


class NotFound(CommandError):
    status_code = 404


class TitleExists(CommandError):
    status_code = 409


class AlreadyVoted(CommandError):
    status_code = 409


class NotVoted(CommandError):
    status_code = 409


def _ensure_user(cur, nickname):
    nickname = (nickname or "").strip()
    if not nickname or len(nickname) > MAX_NICKNAME:
        raise ValidationError("昵称需为 1-32 个字符")
    cur.execute(
        "INSERT IGNORE INTO users (nickname) VALUES (%s)",
        (nickname,),
    )
    cur.execute("SELECT id FROM users WHERE nickname = %s", (nickname,))
    return cur.fetchone()["id"]


def _add_event(cur, aggregate_id, event_type, payload):
    cur.execute(
        "INSERT INTO events (aggregate_id, event_type, payload) VALUES (%s, %s, %s)",
        (aggregate_id, event_type, json.dumps(payload, ensure_ascii=False)),
    )


def _parse_tags(raw):
    if not raw:
        return []
    if isinstance(raw, str):
        parts = raw.replace("，", ",").split(",")
    else:
        parts = list(raw)
    tags = [p.strip() for p in parts if p and p.strip()]
    return tags[:MAX_TAGS]


def create_question(nickname, title, content, tags=None):
    title = (title or "").strip()
    content = (content or "").strip()
    if not title:
        raise ValidationError("标题不能为空")
    if len(title) > MAX_TITLE:
        raise ValidationError(f"标题不能超过 {MAX_TITLE} 个字")
    if not content:
        raise ValidationError("问题内容不能为空")

    tag_list = _parse_tags(tags)
    with transaction() as cur:
        user_id = _ensure_user(cur, nickname)
        try:
            cur.execute(
                "INSERT INTO questions (title, content, author_id, tags) "
                "VALUES (%s, %s, %s, %s)",
                (title, content, user_id, ",".join(tag_list)),
            )
        except pymysql.err.IntegrityError as exc:
            if exc.args[0] == 1062:
                raise TitleExists("标题已存在，请换一个标题") from exc
            raise
        question_id = cur.lastrowid
        _add_event(
            cur,
            question_id,
            "QUESTION_CREATED",
            {
                "question_id": question_id,
                "title": title,
                "author": nickname.strip(),
                "tags": tag_list,
            },
        )
    return {"question_id": question_id, "title": title}


def create_answer(nickname, question_id, content):
    content = (content or "").strip()
    if not content:
        raise ValidationError("回答内容不能为空")

    with transaction() as cur:
        user_id = _ensure_user(cur, nickname)
        cur.execute(
            "SELECT id FROM questions WHERE id = %s AND status = 1 FOR UPDATE",
            (question_id,),
        )
        if cur.fetchone() is None:
            raise NotFound("问题不存在")

        cur.execute(
            "INSERT INTO answers (question_id, content, author_id) VALUES (%s, %s, %s)",
            (question_id, content, user_id),
        )
        answer_id = cur.lastrowid
        # 计数与回答插入同事务
        cur.execute(
            "UPDATE questions SET answer_count = answer_count + 1 WHERE id = %s",
            (question_id,),
        )
        _add_event(
            cur,
            question_id,
            "ANSWER_CREATED",
            {
                "question_id": question_id,
                "answer_id": answer_id,
                "author": nickname.strip(),
            },
        )
    return {"answer_id": answer_id, "question_id": question_id}


_VOTE_TABLE = {"question": "questions", "answer": "answers"}


def vote(nickname, target_type, target_id, direction):
    if target_type not in _VOTE_TABLE:
        raise ValidationError("target_type 只能是 question 或 answer")
    if direction not in (1, -1):
        raise ValidationError("direction 只能是 1(赞) 或 -1(踩)")

    table = _VOTE_TABLE[target_type]
    column = "upvotes" if direction == 1 else "downvotes"

    with transaction() as cur:
        user_id = _ensure_user(cur, nickname)

        if target_type == "question":
            cur.execute(
                "SELECT id FROM questions WHERE id = %s AND status = 1 FOR UPDATE",
                (target_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise NotFound("问题不存在")
            question_id = target_id
        else:
            cur.execute(
                "SELECT id, question_id FROM answers WHERE id = %s FOR UPDATE",
                (target_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise NotFound("回答不存在")
            question_id = row["question_id"]

        try:
            cur.execute(
                "INSERT INTO votes (target_type, target_id, user_id, direction) "
                "VALUES (%s, %s, %s, %s)",
                (target_type, target_id, user_id, direction),
            )
        except pymysql.err.IntegrityError as exc:
            if exc.args[0] == 1062:
                raise AlreadyVoted("你已经投过票，请先取消后再投") from exc
            raise

        cur.execute(
            f"UPDATE {table} SET {column} = {column} + 1 WHERE id = %s",
            (target_id,),
        )
        cur.execute(
            f"SELECT upvotes, downvotes FROM {table} WHERE id = %s", (target_id,)
        )
        counts = cur.fetchone()
        _add_event(
            cur,
            question_id,
            "VOTE_CHANGED",
            {
                "question_id": question_id,
                "target_type": target_type,
                "target_id": target_id,
            },
        )
    return {
        "target_type": target_type,
        "target_id": target_id,
        "upvotes": counts["upvotes"],
        "downvotes": counts["downvotes"],
    }


def unvote(nickname, target_type, target_id):
    if target_type not in _VOTE_TABLE:
        raise ValidationError("target_type 只能是 question 或 answer")

    table = _VOTE_TABLE[target_type]

    with transaction() as cur:
        user_id = _ensure_user(cur, nickname)

        cur.execute(
            "SELECT direction FROM votes "
            "WHERE target_type = %s AND target_id = %s AND user_id = %s FOR UPDATE",
            (target_type, target_id, user_id),
        )
        row = cur.fetchone()
        if row is None:
            raise NotVoted("你还没有投过票")

        cur.execute(
            "DELETE FROM votes WHERE target_type = %s AND target_id = %s AND user_id = %s",
            (target_type, target_id, user_id),
        )
        column = "upvotes" if row["direction"] == 1 else "downvotes"
        cur.execute(
            f"UPDATE {table} SET {column} = GREATEST({column} - 1, 0) WHERE id = %s",
            (target_id,),
        )
        cur.execute(
            f"SELECT upvotes, downvotes FROM {table} WHERE id = %s", (target_id,)
        )
        counts = cur.fetchone()

        if target_type == "question":
            question_id = target_id
        else:
            cur.execute(
                "SELECT question_id FROM answers WHERE id = %s", (target_id,)
            )
            answer_row = cur.fetchone()
            question_id = answer_row["question_id"] if answer_row else 0

        _add_event(
            cur,
            question_id,
            "VOTE_CHANGED",
            {
                "question_id": question_id,
                "target_type": target_type,
                "target_id": target_id,
            },
        )
    return {
        "target_type": target_type,
        "target_id": target_id,
        "upvotes": counts["upvotes"],
        "downvotes": counts["downvotes"],
    }
