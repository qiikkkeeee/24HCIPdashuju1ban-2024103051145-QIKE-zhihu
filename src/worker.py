"""投影 Worker：常驻进程，轮询事件表并把变化同步到 MongoDB 读模型。

启动：python src/worker.py
"""
import time

import projector


def main(interval=0.5):
    print("[worker] 投影器已启动，按 Ctrl+C 退出")
    while True:
        try:
            processed, failed = projector.process_pending(limit=100)
            if processed or failed:
                print(f"[worker] 本批处理 {processed} 条，失败 {failed} 条")
        except KeyboardInterrupt:
            print("\n[worker] 已停止")
            break
        except Exception as exc:
            print(f"[worker] 轮询异常: {exc}")
            time.sleep(2)
            continue
        time.sleep(interval)


if __name__ == "__main__":
    main()
