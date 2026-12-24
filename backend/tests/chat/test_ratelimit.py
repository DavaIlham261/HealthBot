from app.core.ratelimit import SlidingWindowLimiter


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_batas_dan_jendela_bergeser():
    clock = FakeClock()
    lim = SlidingWindowLimiter(2, 60, clock=clock)
    assert lim.check("a") is None
    assert lim.check("a") is None
    wait = lim.check("a")
    assert wait is not None and 59 <= wait <= 60
    clock.t += 61
    assert lim.check("a") is None


def test_kunci_terpisah_dan_penolakan_tidak_dicatat():
    clock = FakeClock()
    lim = SlidingWindowLimiter(1, 10, clock=clock)
    assert lim.check("a") is None
    assert lim.check("b") is None
    assert lim.check("a") is not None
    clock.t += 10
    assert lim.check("a") is None  # tidak "terhukum" oleh percobaan yang ditolak
