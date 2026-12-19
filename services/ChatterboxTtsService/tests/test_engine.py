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


def test_out_of_memory_errors_become_device_memory_errors():
    from app.engine import DeviceMemoryError, _synthesis_error

    assert isinstance(_synthesis_error(RuntimeError("MPS backend out of memory (MPS allocated: 3.51 GB)")),
                      DeviceMemoryError)
    other = _synthesis_error(RuntimeError("shape mismatch"))
    assert not isinstance(other, DeviceMemoryError) and str(other) == "shape mismatch"


@pytest.mark.parametrize("used, expected", [(10 * 2**30, False), (11 * 2**30, True)])
def test_mps_memory_is_exhausted_past_the_restart_fraction(monkeypatch, used, expected):
    from app.engine import mps_memory_exhausted

    torch = SimpleNamespace(mps=SimpleNamespace(recommended_max_memory=lambda: 18 * 2**30,
                                                driver_allocated_memory=lambda: used))
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setenv("PYTORCH_MPS_HIGH_WATERMARK_RATIO", "0.8")
    # Limit 18 GB x 0.8 = 14.4 GB; 75 % of it is 10.8 GB.
    assert mps_memory_exhausted(0.75) is expected


def test_disabled_mps_limit_never_requests_a_restart(monkeypatch):
    from app.engine import mps_memory_exhausted

    torch = SimpleNamespace(mps=SimpleNamespace(recommended_max_memory=lambda: 18 * 2**30,
                                                driver_allocated_memory=lambda: 40 * 2**30))
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setenv("PYTORCH_MPS_HIGH_WATERMARK_RATIO", "0.0")
    assert mps_memory_exhausted(0.75) is False


def test_cpu_engine_never_reports_exhausted_memory():
    from app.engine import ChatterboxEngine

    assert ChatterboxEngine("revision", device="cpu").memory_exhausted() is False


def test_worker_restarter_writes_the_marker_then_shuts_down_gracefully(monkeypatch, tmp_path):
    import signal
    from app.main import worker_restarter

    signals = []
    monkeypatch.setattr("os.kill", lambda pid, sig: signals.append(sig))
    marker = tmp_path / ".restart-worker"
    assert worker_restarter(None) is None and worker_restarter("") is None
    worker_restarter(str(marker))()
    assert marker.is_file() and signals == [signal.SIGTERM]
