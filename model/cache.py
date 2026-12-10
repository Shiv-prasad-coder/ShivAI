"""Remember answers from the internet, but not failures for long.

functools.lru_cache would also remember "no answer", so one network blip
or rate limit would make that exact question fail until the app restarts.
Here empty results (None, [], "") are only kept for MISS_SECONDS.
"""

import functools
import threading
import time
from collections import OrderedDict

MISS_SECONDS = 120


def remember(maxsize=128, miss_seconds=MISS_SECONDS):
    def decorate(function):
        results = OrderedDict()   # key -> (value, expires or None)
        lock = threading.Lock()

        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            key = (args, tuple(sorted(kwargs.items())))
            with lock:
                if key in results:
                    value, expires = results[key]
                    if expires is None or time.monotonic() < expires:
                        results.move_to_end(key)
                        return value
                    del results[key]
            value = function(*args, **kwargs)
            with lock:
                results[key] = (value, None if value else time.monotonic() + miss_seconds)
                results.move_to_end(key)
                while len(results) > maxsize:
                    results.popitem(last=False)
            return value

        def cache_clear():
            with lock:
                results.clear()

        wrapper.cache_clear = cache_clear
        return wrapper

    return decorate
