#!/usr/bin/env bash
set -euo pipefail
SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
cd "$(dirname "$0")/../services/ChatterboxTtsService"
if [[ "$(uname -s)" != Darwin ]]; then
    echo "This command needs native macOS. Use make up for Docker CPU mode." >&2
    exit 1
fi
case "${1:-run}" in
install)
    # Native tools only: Homebrew Python 3.11 and FFmpeg (skipped when already present), then the worker environment.
    command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh" >&2; exit 1; }
    missing=()
    command -v python3.11 >/dev/null || missing+=(python@3.11)
    command -v ffmpeg >/dev/null || missing+=(ffmpeg)
    if ((${#missing[@]})); then
        brew install "${missing[@]}"
    else
        echo "Python 3.11 and FFmpeg are already installed."
    fi
    exec bash "$SCRIPT" setup
    ;;
setup)
    command -v ffmpeg >/dev/null || { echo "Install FFmpeg first (brew install ffmpeg)." >&2; exit 1; }
    python3.11 -m venv .venv
    .venv/bin/python -m pip install --upgrade pip
    # resemble-perth imports pkg_resources, which newer setuptools releases no longer ship.
    .venv/bin/python -m pip install "setuptools<81"
    .venv/bin/python -m pip install -r requirements.lock.txt
    .venv/bin/python -m pip install --no-deps -r requirements.txt
    ;;
run)
    [[ -x .venv/bin/python ]] || { echo "Run make mac-setup first." >&2; exit 1; }
    export TTS_DEVICE="${TTS_DEVICE:-auto}"
    export TTS_DATA_DIR="${TTS_DATA_DIR:-$PWD/data}"
    export HF_HOME="${HF_HOME:-$PWD/models}"
    export TTS_BATCH_ENABLED="${TTS_BATCH_ENABLED:-true}"
    export PYTORCH_ENABLE_MPS_FALLBACK=1
    # PyTorch lets MPS grow to 1.7x the GPU's recommended working set (about 30 GB on a 24 GB Mac), so the cache
    # pushes macOS into swap. Cap it near the working set and start freeing cached buffers earlier.
    export PYTORCH_MPS_HIGH_WATERMARK_RATIO="${PYTORCH_MPS_HIGH_WATERMARK_RATIO:-0.8}"
    export PYTORCH_MPS_LOW_WATERMARK_RATIO="${PYTORCH_MPS_LOW_WATERMARK_RATIO:-0.6}"
    # Metal also keeps memory PyTorch cannot free; when it nears the cap, the worker writes this file and exits
    # between chunks, and this loop starts a fresh process that resumes the batch from its checkpoints.
    mkdir -p "$TTS_DATA_DIR"
    export TTS_RESTART_FILE="$TTS_DATA_DIR/.restart-worker"
    rm -f "$TTS_RESTART_FILE"
    while true; do
        status=0
        # Explicit opt-in binding for Docker Desktop to reach the native host worker. A memory restart must not wait
        # forever for a connection that stays open (Docker Desktop's proxy keeps streamed MP3 responses alive), so
        # cut graceful shutdown short after 30 seconds.
        .venv/bin/python -m uvicorn app.main:app --host "${TTS_HOST:-0.0.0.0}" --port 5081 --workers 1 \
            --timeout-graceful-shutdown 30 || status=$?
        [[ -f "$TTS_RESTART_FILE" ]] || exit "$status"
        rm -f "$TTS_RESTART_FILE"
        echo "Restarting the worker to free GPU memory; the batch resumes from its checkpoints."
    done
    ;;
*) echo "Usage: $0 install|setup|run" >&2; exit 1 ;;
esac
