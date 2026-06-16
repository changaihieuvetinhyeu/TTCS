import time
from collections import OrderedDict


class TTLCache:
    def __init__(self, max_size=256, ttl_seconds=300):
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self.store = OrderedDict()

    def get(self, key):
        item = self.store.get(key)
        if not item:
            return None
        value, ts = item
        if time.time() - ts > self.ttl_seconds:
            self.store.pop(key, None)
            return None
        return value

    def set(self, key, value):
        if key in self.store:
            self.store.pop(key)
        self.store[key] = (value, time.time())
        while len(self.store) > self.max_size:
            self.store.popitem(last=False)
