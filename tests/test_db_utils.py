import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import db_utils


class FakeTable:
    """Answers like Supabase: never more than `cap` rows at a time."""
    def __init__(self, total, cap): self.total, self.cap, self.requests = total, cap, 0
    def table(self, _): return self
    def select(self, *_, **__): return self
    def order(self, _): return self
    def range(self, a, b): self.a, self.b = a, min(b, a + self.cap - 1); return self
    def execute(self):
        self.requests += 1
        return SimpleNamespace(data=[{"id": i} for i in range(self.a, min(self.b + 1, self.total))], count=self.total)


def test_gets_every_row():
    for total, cap, requests in [(0, 1000, 1), (886, 1000, 1), (1000, 1000, 1), (2500, 1000, 3), (1200, 500, 3)]:
        t = FakeTable(total, cap)
        assert [r["id"] for r in db_utils.fetch_all(t, "swings")] == list(range(total))
        assert t.requests == requests
