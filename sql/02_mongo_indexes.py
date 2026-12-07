"""MongoDB 集合与索引初始化（读模型）。

用法：python sql/02_mongo_indexes.py
幂等：重复执行只会确认索引存在。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from db import get_mongo  # noqa: E402

QUESTIONS = "questions_doc"
TAG_STATS = "tag_stats"
CHECKPOINT = "projection_checkpoint"


def main():
    db = get_mongo()

    db[QUESTIONS].create_index(
        [("title", "text"), ("summary", "text")], name="idx_text"
    )
    db[QUESTIONS].create_index([("hot_score", -1)], name="idx_hot")
    db[QUESTIONS].create_index([("tags", 1)], name="idx_tags")

    db[TAG_STATS].create_index([("hot_score", -1)], name="idx_tag_hot")

    db[CHECKPOINT].update_one(
        {"_id": "default"},
        {"$setOnInsert": {"last_event_id": 0}},
        upsert=True,
    )

    print("MongoDB 索引：")
    for coll in (QUESTIONS, TAG_STATS, CHECKPOINT):
        print(f"  {coll}: {list(db[coll].list_indexes())}")
    print("初始化完成。")


if __name__ == "__main__":
    main()
