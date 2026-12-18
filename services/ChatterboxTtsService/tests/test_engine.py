import sys
from types import SimpleNamespace

import pytest

from app.engine import release_device_memory


@pytest.fixture
def fake_torch(monkeypatch):
    calls: list[str] = []
    torch = SimpleNamespace(
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
        mps=SimpleNamespace(
            synchronize=lambda: calls.append("mps.synchronize"),
            empty_cache=lambda: calls.append("mps.empty_cache"),
        ),
        cuda=SimpleNamespace(
            is_available=lambda: True,
            empty_cache=lambda: calls.append("cuda.empty_cache"),
        ),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    return calls


def test_mps_cache_is_released_after_synchronizing(fake_torch):
    release_device_memory("mps")
    assert fake_torch == ["mps.synchronize", "mps.empty_cache"]


def test_cuda_cache_is_released(fake_torch):
    release_device_memory("cuda:0")
    assert fake_torch == ["cuda.empty_cache"]


def test_cpu_releases_no_accelerator_cache(fake_torch):
    release_device_memory("cpu")
    assert fake_torch == []


def test_release_failures_never_reach_synthesis(monkeypatch):
    def broken():
        raise RuntimeError("driver error")

    torch = SimpleNamespace(
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
        mps=SimpleNamespace(synchronize=broken, empty_cache=broken),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    release_device_memory("mps")
