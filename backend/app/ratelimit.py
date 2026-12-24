import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from app.config import settings

# ponytail: in-memory, per process, keyed by the socket IP. Behind a proxy or with
# several workers, move this to the proxy or Redis.
hits: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(request: Request) -> None:
    """Sliding window: at most N requests per client in any 60 seconds."""
    now = time.monotonic()
    window = hits[request.client.host if request.client else "unknown"]
    while window and now - window[0] >= 60:
        window.popleft()
    if len(window) >= settings.rate_limit_per_minute:
        retry = int(60 - (now - window[0])) + 1
        raise HTTPException(429, "Too many requests, try again shortly.",
                            headers={"Retry-After": str(retry)})
    window.append(now)
