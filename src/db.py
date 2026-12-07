"""数据库连接：MySQL（命令侧）与 MongoDB（查询侧）。"""
from contextlib import contextmanager

import pymysql
from pymongo import MongoClient

import config

_mongo_client = None


def get_mysql():
    """新建一个 MySQL 连接（DictCursor，手动提交）。"""
    return pymysql.connect(
        host=config.MYSQL_HOST,
        port=config.MYSQL_PORT,
        user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        database=config.MYSQL_DB,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )


@contextmanager
def transaction():
    """事务上下文：正常退出提交，异常回滚。"""
    conn = get_mysql()
    try:
        conn.begin()
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def mysql_cursor():
    """只读查询用的游标（自动提交）。"""
    conn = get_mysql()
    conn.autocommit(True)
    try:
        with conn.cursor() as cur:
            yield cur
    finally:
        conn.close()


def get_mongo():
    """返回 MongoDB 数据库对象（单例连接）。"""
    global _mongo_client
    if _mongo_client is None:
        _mongo_client = MongoClient(config.MONGO_URI)
    return _mongo_client[config.MONGO_DB]
