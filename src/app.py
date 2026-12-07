"""Flask 入口：路由只做参数校验与转发，业务逻辑在 command_service / query_service。

启动：
    python src/app.py
"""
import functools

from flask import Flask, jsonify, render_template, request, session

import command_service as cmd
import query_service as qry
from db import get_mongo, get_mysql

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False
# 本地演示用固定密钥即可；部署时改为环境变量
app.secret_key = "zhihu-cqrs-demo-secret"


def api(func):
    """统一异常处理：CommandError 转成 4xx JSON，其余转 500。"""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except cmd.CommandError as exc:
            return jsonify({"success": False, "error": str(exc)}), exc.status_code
        except Exception as exc:  # 便于调试，返回具体原因
            app.logger.exception("接口异常")
            return jsonify({"success": False, "error": str(exc)}), 500

    return wrapper


def current_nickname(payload=None):
    nickname = session.get("nickname")
    if not nickname and payload:
        nickname = payload.get("nickname")
    if not nickname:
        raise cmd.ValidationError("请先输入昵称进入网站")
    return nickname.strip()


@app.get("/")
def index():
    return render_template("index.html", nickname=session.get("nickname", ""))


@app.post("/api/login")
@api
def login():
    data = request.get_json(silent=True) or {}
    nickname = (data.get("nickname") or "").strip()
    if not nickname or len(nickname) > 32:
        raise cmd.ValidationError("昵称需为 1-32 个字符")
    # 提前落库，保证后续投票有用户可关联
    with cmd.transaction() as cur:
        user_id = cmd._ensure_user(cur, nickname)
    session["nickname"] = nickname
    return jsonify({"success": True, "nickname": nickname, "user_id": user_id})


@app.post("/api/logout")
def logout():
    session.pop("nickname", None)
    return jsonify({"success": True})


@app.get("/api/me")
def me():
    return jsonify({"success": True, "nickname": session.get("nickname", "")})


@app.get("/api/questions")
@api
def api_list_questions():
    page = request.args.get("page", 1, type=int)
    size = request.args.get("size", 20, type=int)
    keyword = request.args.get("q", "").strip() or None
    data = qry.list_questions(page=page, size=size, keyword=keyword)
    data["success"] = True
    return jsonify(data)


@app.get("/api/questions/<int:question_id>")
@api
def api_question_detail(question_id):
    doc = qry.get_question(question_id)
    if doc is None:
        raise cmd.NotFound("问题不存在或尚未同步")
    answer_ids = [a["answer_id"] for a in doc.get("top_answers", [])]
    nickname = session.get("nickname")
    data = {
        "success": True,
        "question": doc,
        "my_votes": {
            "question": qry.get_vote_state(nickname, "question", [question_id]).get(
                str(question_id)
            ),
            **qry.get_vote_state(nickname, "answer", answer_ids),
        },
    }
    return jsonify(data)


@app.get("/api/questions/<int:question_id>/answers")
@api
def api_answers(question_id):
    page = request.args.get("page", 1, type=int)
    size = request.args.get("size", 20, type=int)
    data = qry.list_answers(question_id, page=page, size=size)
    nickname = session.get("nickname")
    data["my_votes"] = qry.get_vote_state(
        nickname, "answer", [row["id"] for row in data["items"]]
    )
    data["success"] = True
    return jsonify(data)


@app.post("/api/questions")
@api
def api_create_question():
    data = request.get_json(silent=True) or {}
    nickname = current_nickname(data)
    result = cmd.create_question(
        nickname, data.get("title"), data.get("content"), data.get("tags")
    )
    return jsonify({"success": True, **result})


@app.post("/api/questions/<int:question_id>/answers")
@api
def api_create_answer(question_id):
    data = request.get_json(silent=True) or {}
    nickname = current_nickname(data)
    result = cmd.create_answer(nickname, question_id, data.get("content"))
    return jsonify({"success": True, **result})


@app.post("/api/vote")
@api
def api_vote():
    data = request.get_json(silent=True) or {}
    nickname = current_nickname(data)
    result = cmd.vote(
        nickname,
        data.get("target_type"),
        int(data.get("target_id", 0)),
        int(data.get("direction", 0)),
    )
    return jsonify({"success": True, **result})


@app.post("/api/unvote")
@api
def api_unvote():
    data = request.get_json(silent=True) or {}
    nickname = current_nickname(data)
    result = cmd.unvote(
        nickname, data.get("target_type"), int(data.get("target_id", 0))
    )
    return jsonify({"success": True, **result})


@app.get("/api/health")
@api
def health():
    mysql_ok = mongo_ok = False
    try:
        conn = get_mysql()
        conn.ping(reconnect=False)
        conn.close()
        mysql_ok = True
    except Exception:
        pass
    try:
        get_mongo().client.admin.command("ping")
        mongo_ok = True
    except Exception:
        pass
    status = 200 if mysql_ok and mongo_ok else 503
    return (
        jsonify({"success": mysql_ok and mongo_ok, "mysql": mysql_ok, "mongo": mongo_ok}),
        status,
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
