import asyncio

import pytest

from app.services.ratelimit import SearchLimiter, Throttle, backoff_delay


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.t += s
        await asyncio.sleep(0)


def make(**kw):
    clock = FakeClock()
    lim = SearchLimiter(clock=clock, sleep=clock.sleep, **kw)
    return lim, clock


async def test_min_gap_between_starts():
    lim, clock = make(max_concurrent=5, min_gap=2.0, per_hour=3600, burst=10)
    starts = []
    for _ in range(3):
        await lim.acquire()
        starts.append(clock.t)
        lim.release()
    assert starts[1] - starts[0] >= 2.0 - 1e-9
    assert starts[2] - starts[1] >= 2.0 - 1e-9


async def test_concurrency_cap():
    lim, clock = make(max_concurrent=2, min_gap=0, per_hour=3600, burst=10)
    await lim.acquire()
    await lim.acquire()
    assert lim.active == 2
    waiter = asyncio.create_task(lim.acquire())
    for _ in range(5):
        await asyncio.sleep(0)
    assert not waiter.done()
    lim.release()
    await asyncio.wait_for(waiter, 1)
    assert lim.active == 2


async def test_burst_then_hourly_rate():
    lim, clock = make(max_concurrent=10, min_gap=0, per_hour=360, burst=3)  # 1 token / 10 s
    t0 = clock.t
    for _ in range(3):
        await lim.acquire()
        lim.release()
    assert clock.t == t0  # burst is immediate
    await lim.acquire()
    lim.release()
    assert clock.t - t0 == pytest.approx(10.0, abs=0.01)


async def test_hourly_budget_respected_over_time():
    lim, clock = make(max_concurrent=10, min_gap=0, per_hour=200, burst=10)
    t0 = clock.t
    n = 0
    while clock.t - t0 < 3600:
        await lim.acquire()
        lim.release()
        n += 1
    assert n <= 200 + 10 + 1


async def test_background_yields_to_user_work():
    lim, clock = make(max_concurrent=1, min_gap=0, per_hour=3600, burst=10)
    await lim.acquire()  # occupy the only slot
    order = []

    async def user():
        await lim.acquire(background=False)
        order.append("user")

    async def bg():
        await lim.acquire(background=True)
        order.append("bg")

    tb = asyncio.create_task(bg())
    await asyncio.sleep(0)
    tu = asyncio.create_task(user())
    await asyncio.sleep(0)
    lim.release()
    await asyncio.wait_for(tu, 5)
    lim.release()
    await asyncio.wait_for(tb, 5)
    assert order == ["user", "bg"]


async def test_spare_capacity():
    lim, clock = make(max_concurrent=2, min_gap=0, per_hour=60, burst=4)
    assert lim.has_spare_capacity()
    for _ in range(3):
        await lim.acquire()
        lim.release()
    assert not lim.has_spare_capacity()  # 1 token left of 4
    clock.t += 3600
    assert lim.has_spare_capacity()


async def test_reconfigure_clamps_tokens():
    lim, clock = make(max_concurrent=2, min_gap=2, per_hour=200, burst=10)
    lim.reconfigure(1, 6.0, 60, 3)
    assert lim.tokens <= 3 and lim.max_concurrent == 1


async def test_throttle_spacing_and_penalty():
    clock = FakeClock()
    th = Throttle(1.0, clock=clock, sleep=clock.sleep)
    t0 = clock.t
    await th.wait()
    await th.wait()
    assert clock.t - t0 == pytest.approx(1.0)
    th.penalize(30)
    await th.wait()
    assert clock.t - t0 == pytest.approx(31.0)


def test_backoff_caps_at_five_minutes():
    assert backoff_delay(0) == 5
    assert backoff_delay(3) == 40
    assert backoff_delay(20) == 300
