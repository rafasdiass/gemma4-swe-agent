# SES-1 smoke (DEC-005 / T-11) - Kaggle L4x4, internet OFF.
#
# Goals (all DEC-005 [A MEDIR NA S1] items):
#   1. image inventory: python/pip freeze (torch/transformers/accelerate/qat loaders)
#   2. locate the attached QAT W4A16 checkpoint under /kaggle/input
#   3. offline wheel install fallback for peft/accelerate if missing (G5)
#   4. 1k-step-capable smoke: --max-steps 50 optimizer steps, G1/G2 triggers live
#   5. metrics.json + settings echo in /kaggle/working
# No competition data content is printed here - only paths and aggregates.

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

INPUT = Path("/kaggle/input")
WORKING = Path("/kaggle/working")
WHEELS_CANDIDATES = (
    INPUT / "gemma4-deps-wheels",
    *INPUT.glob("datasets/*/gemma4-deps-wheels"),
)
PAIRS_CANDIDATES = (
    INPUT / "gemma4-sft-pairs" / "pairs.jsonl",
    *INPUT.glob("datasets/*/gemma4-sft-pairs/pairs.jsonl"),
)
MAX_STEPS = 50  # SES-1 smoke budget (~<=45 min at G2 threshold s/step)

REQUIRED_PACKAGES = ("peft", "accelerate", "transformers", "safetensors", "compressed_tensors")


def sh(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    out = (proc.stdout + proc.stderr).strip()
    return out[-3000:] if len(out) > 3000 else out


def image_report() -> None:
    print("=== [A MEDIR #1] image inventory ===")
    print(sh([sys.executable, "--version"]))
    print(sh([sys.executable, "-m", "pip", "freeze"]))
    for name in REQUIRED_PACKAGES:
        try:
            module = __import__(name)
            print(f"preinstalled: {name} {module.__version__}")
        except (ImportError, AttributeError):
            print(f"preinstalled: {name} MISSING")


def wheels_dir() -> Path | None:
    for path in WHEELS_CANDIDATES:
        if path.exists():
            return path
    return None


def wheel_install_check() -> None:
    """G5 (DEC-005): offline deps from the wheels dataset; never uses the network."""
    missing = []
    for name in REQUIRED_PACKAGES:
        try:
            __import__(name)
        except ImportError:
            missing.append(name)
    wheels = wheels_dir()
    if not missing:
        return
    if wheels is None:
        print(f"WHEELS_DIR ausente: faltando {missing} - G5 escalation pendente")
        return
    spec = list(missing)
    result = sh(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--find-links",
            str(wheels),
            *spec,
        ]
    )
    print("wheel install (offline):")
    print(result[-1500:])


def find_model_dir() -> Path | None:
    """Locate a checkpoint root: a directory containing config.json + *.safetensors."""
    print("=== [A MEDIR #2] locate QAT checkpoint ===")
    candidates: list[Path] = []
    for config_file in INPUT.rglob("config.json"):
        weights = list(config_file.parent.glob("*.safetensors"))
        if weights:
            candidates.append(config_file.parent)
    for candidate in candidates[:10]:
        size_mb = sum(file.stat().st_size for file in candidate.rglob("*") if file.is_file())
        print(f"candidate: {candidate} (~{size_mb // 2**20} MB)")
    if candidates:
        chosen = max(
            candidates,
            key=lambda path: sum(file.stat().st_size for file in path.rglob("*") if file.is_file()),
        )
        print(f"model_dir escolhido: {chosen}")
        return chosen
    print("NENHUM checkpoint com config.json+safetensors no input!")
    return None


def find_pairs() -> Path | None:
    for path in PAIRS_CANDIDATES:
        if path.exists():
            return path
    for pairs in INPUT.rglob("pairs.jsonl"):
        return pairs
    return None


def main() -> int:
    WORKING.mkdir(parents=True, exist_ok=True)
    image_report()
    wheel_install_check()
    model_dir = find_model_dir()
    pairs_path = find_pairs()
    print(f"pairs: {pairs_path}")
    if model_dir is None or pairs_path is None:
        print("SES1_ABORT: inputs essenciais ausentes (veja logs acima)")
        return 1
    here_candidates = []
    try:
        here_candidates.append(Path(__file__).resolve().parent)
    except NameError:
        pass
    here_candidates = [Path("/kaggle/input/gemma4-code-ses1")] + here_candidates
    config_path = None
    here = None
    for candidate in here_candidates:
        tl_file = candidate / "train_lora.py"
        cfg = candidate / "train_lora_v1.yaml"
        if tl_file.exists() and cfg.exists():
            here = candidate
            config_path = cfg
            break
    if here is None or config_path is None:
        print(
            "SES1_ABORT: train_lora.py/train_lora_v1.yaml não encontrados em:",
            [str(c) for c in here_candidates],
        )
        # debug inventory
        for root in ("/kaggle/src", "/kaggle/working"):
            root_path = Path(root)
            if root_path.exists():
                print(f"ls {root}:", sorted(p.name for p in root_path.iterdir())[:30])
        return 1
    sys.path.insert(0, str(here))
    import train_lora as tl  # noqa: PLC0415

    print("=== smoke: train_lora main(--max-steps 50) ===")
    try:
        code = tl.main(
            [
                "--config",
                str(config_path),
                "--data",
                str(pairs_path),
                "--model",
                str(model_dir),
                "--max-steps",
                str(MAX_STEPS),
                "--out",
                str(WORKING / "ses1-smoke"),
            ]
        )
    except Exception as exc:  # noqa: BLE001
        print(f"SES1 Exception: {type(exc).__name__}: {exc}")
        return 1
    metrics = WORKING / "ses1-smoke" / "metrics.json"
    if metrics.exists():
        print("=== metrics.json ===")
        print(metrics.read_text(encoding="utf-8")[-4000:])
    print(f"TRAIN_EXIT={code}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
