"""Exercise atomic acquisition from independent clients on CI-only Redis."""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import redis

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.runtime_guard import _LLM_ACQUIRE_LUA, _LLM_RENEW_LUA


def main():
    url = os.environ["ENGBOT_TEST_REDIS_URL"]
    key = "engbot:ci:lease:" + uuid4().hex
    client = redis.Redis.from_url(url)
    barrier = Barrier(8)

    def contend(index):
        worker = redis.Redis.from_url(url)
        try:
            barrier.wait(timeout=5)
            return index, worker.eval(_LLM_ACQUIRE_LUA, 1, key, str(index), 1, 90)
        finally:
            worker.close()

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            accepted = [index for index, acquired in pool.map(contend, range(8)) if acquired]
        assert len(accepted) == 1, accepted
        assert client.eval(_LLM_RENEW_LUA, 1, key, "not-owner", 90) == 0
        assert client.eval(_LLM_RENEW_LUA, 1, key, str(accepted[0]), 90) == 1
        assert client.zcard(key) == 1
    finally:
        client.delete(key)
        client.close()


if __name__ == "__main__":
    main()
