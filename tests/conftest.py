"""測試共用的工具。"""
import sys
from datetime import date

import pytest

from contest_radar import app, cli  # noqa: F401  先載入全部模組，下面才換得到每一個


@pytest.fixture
def as_of(monkeypatch):
    """as_of(2027, 1, 2)：讓程式以為今天是那一天。內容寫死年份的測試都要用，才不會過幾個月就失敗。"""
    def go(*day: int) -> date:
        now = date(*day)

        class Day(date):
            @classmethod
            def today(cls):
                return now
        for name, module in list(sys.modules.items()):
            kind = getattr(module, "date", None)
            if name.startswith("contest_radar") and isinstance(kind, type) and issubclass(kind, date):
                monkeypatch.setattr(module, "date", Day)
        return now
    return go
