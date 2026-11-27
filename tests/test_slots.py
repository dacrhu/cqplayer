"""SlotStore: resampling, downmix, atomic save round-trip, unsupported input."""

from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

from cqplayer.audio.slots import SLOT_COUNT, TARGET_SAMPLERATE, SlotStore


def test_empty_slot_loads_as_none():
    store = SlotStore()
    assert store.load(0) is None
    assert store.has_audio(0) is False
    assert store.duration_s(0) == 0.0


def test_save_and_reload_round_trip():
    store = SlotStore()
    samples = (0.3 * np.sin(2 * np.pi * 440 * np.arange(TARGET_SAMPLERATE) / TARGET_SAMPLERATE)).astype(np.float32)
    store.save_samples(1, samples, TARGET_SAMPLERATE)

    assert store.has_audio(1)
    assert store.slot_path(1).is_file()
    tmp = store.slot_path(1).with_name(store.slot_path(1).name + ".tmp")
    assert not tmp.exists()  # atomic: no leftover temp

    reloaded = SlotStore().load(1)
    assert reloaded is not None
    assert reloaded.shape == (TARGET_SAMPLERATE,)  # mono
    assert reloaded.dtype == np.float32
    assert np.allclose(reloaded, samples, atol=1e-3)
    assert pytest.approx(store.duration_s(1), abs=0.01) == 1.0


def test_resample_44100_to_48000_changes_length():
    store = SlotStore()
    src = np.zeros(44_100, dtype=np.float32)
    store.save_samples(2, src, 44_100)
    out = store.load(2)
    assert out is not None
    # ~1 second at 48 kHz.
    assert abs(len(out) - 48_000) < 50


def test_stereo_file_is_downmixed_to_mono(tmp_path):
    store = SlotStore()
    stereo = np.stack(
        [np.full(1000, 0.5, dtype=np.float32), np.full(1000, -0.5, dtype=np.float32)], axis=1
    )
    src = tmp_path / "stereo.wav"
    sf.write(str(src), stereo, TARGET_SAMPLERATE)
    store.import_file(3, src)
    out = store.load(3)
    assert out is not None
    assert out.ndim == 1
    # 0.5 and -0.5 average to ~0.
    assert abs(float(np.mean(out))) < 1e-3


def test_import_unsupported_file_raises(tmp_path):
    bogus = tmp_path / "notaudio.wav"
    bogus.write_bytes(b"definitely not a wav file")
    store = SlotStore()
    with pytest.raises(Exception):
        store.import_file(4, bogus)
    assert not store.has_audio(4)


def test_clear_removes_file():
    store = SlotStore()
    store.save_samples(5, np.zeros(100, dtype=np.float32), TARGET_SAMPLERATE)
    assert store.has_audio(5)
    store.clear(5)
    assert not store.has_audio(5)
    assert store.load(5) is None


def test_index_bounds():
    store = SlotStore()
    with pytest.raises(IndexError):
        store.load(SLOT_COUNT)
    with pytest.raises(IndexError):
        store.slot_path(-1)
