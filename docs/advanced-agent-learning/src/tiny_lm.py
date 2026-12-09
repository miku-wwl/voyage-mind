"""A CPU-only, random-initialized one-head causal Transformer in NumPy.

This is a teaching model with manual backpropagation, not SFT, LoRA, RL, or a
production language model. It has no external model weights.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np

SEED = 8217
VOCAB = "^$abcdefghijklmnopqrstuvwxyz0123456789 =;,."
TOKEN_TO_ID = {char: index for index, char in enumerate(VOCAB)}
ID_TO_TOKEN = {index: char for char, index in TOKEN_TO_ID.items()}


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def weights_hash(weights: dict[str, np.ndarray]) -> str:
    hasher = hashlib.sha256()
    for name, value in sorted(weights.items()):
        arr = np.ascontiguousarray(value)
        hasher.update(name.encode("ascii") + b"\0")
        hasher.update(str(arr.dtype).encode("ascii") + b"\0")
        hasher.update(np.asarray(arr.shape, dtype=np.int64).tobytes())
        hasher.update(arr.tobytes())
    return hasher.hexdigest()


def make_dataset() -> dict[str, list[str]]:
    cities = ["cedar", "harbor", "maple", "willow", "birch", "delta"]
    days = ["one", "two", "three", "four"]
    routes = ["coast", "forest", "inland"]
    budgets = ["low", "mid", "high"]
    lines = [f"trip={city};day={day};route={route};budget={budget}."
             for city, day, route, budget in itertools.product(cities, days, routes, budgets)]
    rng = np.random.default_rng(SEED)
    rng.shuffle(lines)
    return {"train": lines[:150], "development": lines[150:183], "sealed_evaluation": lines[183:]}


def encode(text: str) -> list[int]:
    return [TOKEN_TO_ID["^"]] + [TOKEN_TO_ID[char] for char in text] + [TOKEN_TO_ID["$"]]


def windows(lines: list[str], context: int) -> tuple[np.ndarray, np.ndarray]:
    xs, ys = [], []
    for line in lines:
        ids = encode(line)
        for start in range(0, len(ids) - context, max(1, context // 2)):
            window = ids[start:start + context + 1]
            if len(window) == context + 1:
                xs.append(window[:-1])
                ys.append(window[1:])
    return np.asarray(xs, dtype=np.int64), np.asarray(ys, dtype=np.int64)


def initialize(rng: np.random.Generator, context: int, width: int) -> dict[str, np.ndarray]:
    scale = 1.0 / np.sqrt(width)
    return {
        "E": rng.normal(0, 0.08, (len(VOCAB), width)).astype(np.float32),
        "P": rng.normal(0, 0.04, (context, width)).astype(np.float32),
        "Wq": rng.normal(0, scale, (width, width)).astype(np.float32),
        "Wk": rng.normal(0, scale, (width, width)).astype(np.float32),
        "Wv": rng.normal(0, scale, (width, width)).astype(np.float32),
        "Wo": rng.normal(0, scale, (width, len(VOCAB))).astype(np.float32),
        "bo": np.zeros(len(VOCAB), dtype=np.float32),
    }


def forward(weights: dict[str, np.ndarray], x_ids: np.ndarray) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    _batch, length = x_ids.shape
    width = weights["E"].shape[1]
    x = weights["E"][x_ids] + weights["P"][:length][None, :, :]
    q, k, v = x @ weights["Wq"], x @ weights["Wk"], x @ weights["Wv"]
    scores = q @ np.swapaxes(k, 1, 2) / np.sqrt(width)
    causal = np.triu(np.ones((length, length), dtype=bool), k=1)
    scores = np.where(causal[None, :, :], -1.0e9, scores)
    scores -= scores.max(axis=-1, keepdims=True)
    attention = np.exp(scores)
    attention /= attention.sum(axis=-1, keepdims=True)
    h = attention @ v
    logits = h @ weights["Wo"] + weights["bo"]
    cache = {"x": x, "q": q, "k": k, "v": v, "attention": attention, "h": h}
    return logits, cache


def softmax_loss(logits: np.ndarray, targets: np.ndarray) -> tuple[float, np.ndarray]:
    shifted = logits - logits.max(axis=-1, keepdims=True)
    exp = np.exp(shifted)
    probs = exp / exp.sum(axis=-1, keepdims=True)
    rows = np.arange(targets.shape[0])[:, None]
    cols = np.arange(targets.shape[1])[None, :]
    loss = -np.log(np.maximum(probs[rows, cols, targets], 1e-12)).mean()
    grad = probs
    grad[rows, cols, targets] -= 1.0
    grad /= targets.size
    return float(loss), grad


def backward(weights: dict[str, np.ndarray], cache: dict[str, np.ndarray],
             x_ids: np.ndarray, grad_logits: np.ndarray) -> dict[str, np.ndarray]:
    x, q, k, v = (cache[name] for name in ("x", "q", "k", "v"))
    attention, h = cache["attention"], cache["h"]
    width = x.shape[-1]
    flat_h = h.reshape(-1, width)
    flat_dlogits = grad_logits.reshape(-1, len(VOCAB))
    grad_wo = flat_h.T @ flat_dlogits
    grad_bo = flat_dlogits.sum(axis=0)
    dh = (grad_logits @ weights["Wo"].T).astype(np.float32)

    d_attention = dh @ np.swapaxes(v, 1, 2)
    d_v = np.swapaxes(attention, 1, 2) @ dh
    d_scores = attention * (d_attention - (d_attention * attention).sum(axis=-1, keepdims=True))
    d_scores /= np.sqrt(width)
    d_q = d_scores @ k
    d_k = np.swapaxes(d_scores, 1, 2) @ q

    flat_x = x.reshape(-1, width)
    grad_wq = flat_x.T @ d_q.reshape(-1, width)
    grad_wk = flat_x.T @ d_k.reshape(-1, width)
    grad_wv = flat_x.T @ d_v.reshape(-1, width)
    d_x = d_q @ weights["Wq"].T + d_k @ weights["Wk"].T + d_v @ weights["Wv"].T
    grad_e = np.zeros_like(weights["E"])
    np.add.at(grad_e, x_ids.reshape(-1), d_x.reshape(-1, width))
    grad_p = d_x.sum(axis=0)
    return {"E": grad_e, "P": grad_p, "Wq": grad_wq, "Wk": grad_wk,
            "Wv": grad_wv, "Wo": grad_wo, "bo": grad_bo}


def evaluate(weights: dict[str, np.ndarray], xs: np.ndarray, ys: np.ndarray, batch_size: int = 64) -> float:
    if ys.size == 0:
        raise ValueError("Evaluation requires at least one target token.")
    total_loss = 0.0
    for start in range(0, len(xs), batch_size):
        batch_targets = ys[start:start + batch_size]
        logits, _ = forward(weights, xs[start:start + batch_size])
        loss, _ = softmax_loss(logits, batch_targets)
        total_loss += loss * batch_targets.size
    return total_loss / ys.size


def count_shared_windows(
    train_x: np.ndarray, train_y: np.ndarray,
    evaluation_x: np.ndarray, evaluation_y: np.ndarray,
) -> int:
    def window_keys(xs: np.ndarray, ys: np.ndarray):
        return zip(map(tuple, xs), ys[:, -1], strict=True) if len(xs) else iter(())

    trained_windows = set(window_keys(train_x, train_y))
    return sum(key in trained_windows for key in window_keys(evaluation_x, evaluation_y))


def greedy_completion(weights: dict[str, np.ndarray], prefix: str, context: int, limit: int = 56) -> str:
    ids = encode(prefix)[:-1]
    for _ in range(limit):
        cropped = ids[-context:]
        x = np.asarray([cropped], dtype=np.int64)
        logits, _ = forward(weights, x)
        next_id = int(np.argmax(logits[0, -1]))
        ids.append(next_id)
        if next_id == TOKEN_TO_ID["$"]:
            break
    return "".join(ID_TO_TOKEN[token] for token in ids if ID_TO_TOKEN[token] not in {"^", "$"})


def _peak_process_memory_bytes() -> tuple[int | None, str]:
    try:
        import psutil  # type: ignore[import-not-found]
        return int(psutil.Process(os.getpid()).memory_info().rss), "psutil current process RSS sampled during training"
    except ImportError:
        pass
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        get_memory = psapi.GetProcessMemoryInfo
        get_memory.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD]
        get_memory.restype = wintypes.BOOL
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if get_memory(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return int(counters.PeakWorkingSetSize), "Windows GetProcessMemoryInfo peak working set"
    return None, "no process-memory API available; peak process memory not measured"


def train(output_dir: Path, *, steps: int = 240, context: int = 24, width: int = 12,
          batch_size: int = 16, learning_rate: float = 0.012,
          require_disjoint_windows: bool = False, dataset: dict[str, list[str]] | None = None,
          seed: int = SEED) -> dict[str, Any]:
    data = make_dataset() if dataset is None else dataset
    dataset_bytes = canonical_json(data)
    split_hashes = {name: digest(canonical_json(rows)) for name, rows in data.items()}
    xs_train, ys_train = windows(data["train"], context)
    xs_dev, ys_dev = windows(data["development"], context)
    xs_test, ys_test = windows(data["sealed_evaluation"], context)
    overlap = {
        "development": count_shared_windows(xs_train, ys_train, xs_dev, ys_dev),
        "sealed_evaluation": count_shared_windows(xs_train, ys_train, xs_test, ys_test),
    }
    if require_disjoint_windows and any(overlap.values()):
        raise ValueError(f"TinyLM evaluation windows overlap training: {overlap}")

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir.parent / "data").mkdir(parents=True, exist_ok=True)
    (output_dir.parent / "data" / "tiny_lm_text_splits.json").write_bytes(dataset_bytes + b"\n")

    rng = np.random.default_rng(seed + 1)
    weights = initialize(rng, context, width)
    initial_hash = weights_hash(weights)
    before_train_loss = evaluate(weights, xs_train, ys_train)
    before_dev_loss = evaluate(weights, xs_dev, ys_dev)
    before_test_loss = evaluate(weights, xs_test, ys_test)
    started = time.perf_counter()
    peak_memory, memory_measurement = _peak_process_memory_bytes()

    first_moment = {name: np.zeros_like(value) for name, value in weights.items()}
    second_moment = {name: np.zeros_like(value) for name, value in weights.items()}
    loss_curve = []
    for step in range(1, steps + 1):
        batch_ids = rng.integers(0, len(xs_train), size=batch_size)
        xb, yb = xs_train[batch_ids], ys_train[batch_ids]
        logits, cache = forward(weights, xb)
        loss, grad_logits = softmax_loss(logits, yb)
        grads = backward(weights, cache, xb, grad_logits)
        for name in weights:
            first_moment[name] = 0.9 * first_moment[name] + 0.1 * grads[name]
            second_moment[name] = 0.999 * second_moment[name] + 0.001 * grads[name] ** 2
            m_hat = first_moment[name] / (1 - 0.9 ** step)
            v_hat = second_moment[name] / (1 - 0.999 ** step)
            weights[name] -= learning_rate * m_hat / (np.sqrt(v_hat) + 1e-8)
        if step == 1 or step % 20 == 0 or step == steps:
            loss_curve.append({"step": step, "batch_cross_entropy": round(loss, 6)})
        if step % 10 == 0:
            sampled, measurement = _peak_process_memory_bytes()
            if sampled is not None:
                peak_memory = max(peak_memory or sampled, sampled)
                memory_measurement = measurement
    wall_seconds = time.perf_counter() - started
    final_hash = weights_hash(weights)
    after_train_loss = evaluate(weights, xs_train, ys_train)
    after_dev_loss = evaluate(weights, xs_dev, ys_dev)
    after_test_loss = evaluate(weights, xs_test, ys_test)
    checkpoint = output_dir / "tiny_causal_lm.npz"
    np.savez_compressed(checkpoint, **weights)
    checkpoint_hash = digest(checkpoint.read_bytes())
    completion = greedy_completion(weights, "trip=", context)
    attention_probe = np.zeros((1, 6), dtype=np.int64)
    _probe_logits, probe_cache = forward(weights, attention_probe)
    attention = probe_cache["attention"]
    upper_triangle_mass = float(np.triu(attention, k=1).sum())
    results = {
        "model_architecture": "random-initialized one-head causal attention language model, manual NumPy backpropagation",
        "parameter_count": int(sum(value.size for value in weights.values())),
        "trainable_parameter_count": int(sum(value.size for value in weights.values())),
        "tokenizer_version": 1,
        "vocabulary_size": len(VOCAB), "vocabulary": VOCAB,
        "dataset_sha256": digest(dataset_bytes),
        "split_hashes": split_hashes,
        "split_sentence_counts": {name: len(rows) for name, rows in data.items()},
        "window_counts": {"train": len(xs_train), "development": len(xs_dev), "sealed_evaluation": len(xs_test)},
        "evaluation_window_overlap_with_train": overlap,
        "evaluation_windows_disjoint_from_train": not any(overlap.values()),
        "evaluation_loss_reduction": "mean per target token",
        "context_length": context, "model_width": width, "batch_size": batch_size,
        "initial_weight_hash": initial_hash, "final_weight_hash": final_hash,
        "weights_changed": initial_hash != final_hash,
        "optimizer": "Adam, beta1=0.9, beta2=0.999, epsilon=1e-8",
        "optimizer_steps": steps, "learning_rate": learning_rate,
        "loss_curve": loss_curve,
        "before_training_evaluation": {"train_cross_entropy": round(before_train_loss, 6),
                                        "development_cross_entropy": round(before_dev_loss, 6),
                                        "sealed_evaluation_cross_entropy": round(before_test_loss, 6)},
        "after_training_evaluation": {"train_cross_entropy": round(after_train_loss, 6),
                                       "development_cross_entropy": round(after_dev_loss, 6),
                                       "sealed_evaluation_cross_entropy": round(after_test_loss, 6)},
        "checkpoint_file": checkpoint.name, "checkpoint_sha256": checkpoint_hash,
        "peak_process_memory_bytes": peak_memory,
        "memory_measurement": memory_measurement,
        "wall_time_seconds": round(wall_seconds, 3),
        "causal_mask_upper_triangle_attention_mass": round(upper_triangle_mass, 10),
        "greedy_completion_from_trip_prefix": completion,
        "scope": "technical exercise only; random initialization; no SFT, LoRA, RL, pretrained base or Agent Lightning training",
    }
    metadata_path = output_dir / "TINY_LM_RESULTS.json"
    metadata_path.write_bytes(canonical_json(results) + b"\n")
    return results
