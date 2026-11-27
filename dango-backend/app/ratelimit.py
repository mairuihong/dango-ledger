"""轻量进程内限流（滑动窗口）。

用途：登录/注册/调试 token 这类「猜密码、刷账号」接口按 IP 限速。
不引第三方依赖：单进程、内存计数，进程重启即清零。
多副本部署时这层只保护单实例，真正的分布式限流需要 Redis/网关，这里不假装有。
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class SlidingWindowLimiter:
    """按 key 计数的滑动窗口限流器（线程安全，时钟可注入便于测试）。"""

    def __init__(
        self,
        limit: int,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = max(int(limit), 1)
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = {}

    def check(self, key: str) -> tuple[bool, float]:
        """命中返回 (True, 0.0)；超限返回 (False, 建议的重试秒数)。"""

        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, [])
            cutoff = now - self.window_seconds
            if hits and hits[0] <= cutoff:
                self._hits[key] = hits = [stamp for stamp in hits if stamp > cutoff]
            if len(hits) >= self.limit:
                retry_after = hits[0] + self.window_seconds - now
                return False, max(round(retry_after, 1), 0.0)
            hits.append(now)
            return True, 0.0

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)
