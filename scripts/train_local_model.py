#!/usr/bin/env python3
"""Train a small local Nexus model on a free Colab or Kaggle T4 GPU.

This script is plain Python. It reads the JSONL dataset built by the Nexus
Local AI panel, fine-tunes a small open instruct model with LoRA, evaluates
it on the fixed held-out test split and writes ``result.json`` plus a model
artifact folder. If a GGUF converter is available it also writes a GGUF file.

No weights are stored in the repository. This script does not call a paid
service. Example:

    python scripts/train_local_model.py \
        --dataset backend/data/local_ai \
        --output artifacts/local_ai_run \
        --base-model Qwen/Qwen2.5-0.5B-Instruct

Use ``--dry-run`` to check the dataset and print the plan without loading a
model or training anything.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TASKS = ("route_pick", "lesson_pick", "judge_fail", "paste_sort")

TASK_INSTRUCTIONS = {
    "route_pick": (
        "You pick the route or task kind for one NexusCore request. "
        "Answer with only one label: site_build, email, research, web, profile, chat, or other."
    ),
    "lesson_pick": (
        "You pick the past lesson that fits a new build or job. "
        "Answer with only the number of the best lesson."
    ),
    "judge_fail": (
        "You classify a failed NexusCore run. "
        "Answer with only one label: guide_miss, step_failure, budget_stop, or generic_failure."
    ),
    "paste_sort": (
        "You sort pasted text into one record type. "
        "Answer with only one label: contact, invoice, link, task, or note."
    ),
}

TASK_LABELS = {
    "route_pick": ["site_build", "email", "research", "web", "profile", "chat", "other"],
    "lesson_pick": ["1", "2", "3"],
    "judge_fail": ["guide_miss", "step_failure", "budget_stop", "generic_failure"],
    "paste_sort": ["contact", "invoice", "link", "task", "note"],
}


def step(number: int, text: str) -> None:
    print(f"\n[{number}] {text}", flush=True)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            rows.append(item)
    return rows


def load_dataset(dataset_arg: str) -> tuple[Path, dict[str, Any], dict[str, dict[str, list[dict[str, Any]]]]]:
    """Return the data folder, manifest and rows per task and split."""
    given = Path(dataset_arg).expanduser().resolve()
    if given.is_file() and given.name == "manifest.json":
        folder = given.parent
        manifest = json.loads(given.read_text(encoding="utf-8"))
    elif given.is_file() and given.suffix == ".jsonl":
        folder = given.parent
        manifest = {"tasks": {}, "total_rows": 0}
    else:
        folder = given
        manifest_path = folder / "manifest.json"
        if not manifest_path.is_file():
            raise SystemExit(
                f"No dataset manifest found at {manifest_path}. Build the dataset in the Local AI panel first."
            )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rows: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for task in TASKS:
        rows[task] = {
            split: read_jsonl(folder / task / f"{split}.jsonl")
            for split in ("train", "val", "test")
        }
    return folder, manifest, rows


def parse_label(task: str, reply: str) -> str | None:
    raw = " ".join(str(reply or "").strip().lower().split())
    if not raw:
        return None
    cleaned = raw.strip(" \t\n\r\"'`*.:-")
    labels = TASK_LABELS.get(task, [])
    for label in sorted(labels, key=len, reverse=True):
        if cleaned == label.lower():
            return label
    for label in sorted(labels, key=len, reverse=True):
        if label.lower() in raw:
            return label
    return None


def format_prompt(tokenizer: Any, task: str, prompt: str) -> str:
    messages = [
        {"role": "system", "content": TASK_INSTRUCTIONS[task]},
        {"role": "user", "content": str(prompt or "")},
    ]
    try:
        return str(
            tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
        )
    except Exception:  # noqa: BLE001 - plain fallback for base models
        return f"{TASK_INSTRUCTIONS[task]}\n\n{prompt}\n\nAnswer:"


def format_training_text(tokenizer: Any, row: dict[str, Any]) -> str:
    task = str(row.get("task") or "")
    prompt = str(row.get("prompt") or "")
    expected = str(row.get("expected") or "")
    messages = [
        {"role": "system", "content": TASK_INSTRUCTIONS.get(task, "")},
        {"role": "user", "content": prompt},
        {"role": "assistant", "content": expected},
    ]
    try:
        return str(tokenizer.apply_chat_template(messages, tokenize=False))
    except Exception:  # noqa: BLE001 - plain fallback for base models
        return f"{TASK_INSTRUCTIONS.get(task, '')}\n\n{prompt}\n\nAnswer: {expected}"


def try_gguf_converter(merged_dir: Path, output_dir: Path) -> Path | None:
    """Convert the merged model to GGUF when a converter is installed."""
    converter = os.environ.get("LLAMA_CPP_CONVERTER", "").strip()
    candidates = [
        converter,
        shutil.which("convert_hf_to_gguf.py") or "",
        shutil.which("convert-hf-to-gguf.py") or "",
        str(Path.home() / "llama.cpp" / "convert_hf_to_gguf.py"),
    ]
    found = next((item for item in candidates if item and Path(item).is_file()), "")
    if not found:
        return None
    target = output_dir / "nexus_local_model.gguf"
    print(f"Converting to GGUF with {found}…", flush=True)
    try:
        completed = subprocess.run(
            [sys.executable, found, str(merged_dir), "--outfile", str(target)],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        print(f"GGUF converter could not start: {exc}", flush=True)
        return None
    if completed.returncode != 0 or not target.is_file():
        print("GGUF conversion did not finish. The merged model folder is still saved.", flush=True)
        if completed.stderr:
            print(completed.stderr[-800:], flush=True)
        return None
    return target


def evaluate_model(model: Any, tokenizer: Any, rows: dict[str, dict[str, list[dict[str, Any]]]]) -> dict[str, Any]:
    """Evaluate the local model on held-out test rows. Local cost is always 0."""
    import torch

    started = time.perf_counter()
    correct_total = 0
    total_rows = 0
    per_task: list[dict[str, Any]] = []
    device = next(model.parameters()).device
    for task in TASKS:
        test_rows = rows.get(task, {}).get("test", [])
        correct = 0
        task_start = time.perf_counter()
        for row in test_rows:
            prompt_text = format_prompt(tokenizer, task, str(row.get("prompt") or ""))
            encoded = tokenizer(prompt_text, return_tensors="pt", truncation=True, max_length=1024)
            encoded = {key: value.to(device) for key, value in encoded.items()}
            with torch.no_grad():
                output = model.generate(
                    **encoded,
                    max_new_tokens=8,
                    do_sample=False,
                    pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
                )
            new_tokens = output[0][encoded["input_ids"].shape[-1] :]
            reply = tokenizer.decode(new_tokens, skip_special_tokens=True)
            label = parse_label(task, reply)
            if label and label.lower() == str(row.get("expected") or "").strip().lower():
                correct += 1
        elapsed = round((time.perf_counter() - task_start) * 1000.0, 3)
        per_task.append(
            {
                "task": task,
                "total": len(test_rows),
                "correct": correct,
                "accuracy": round(correct / len(test_rows), 4) if test_rows else 0.0,
                "cost_cents": 0,
                "ms": elapsed,
            }
        )
        correct_total += correct
        total_rows += len(test_rows)
    total_ms = round((time.perf_counter() - started) * 1000.0, 3)
    return {
        "total": total_rows,
        "correct": correct_total,
        "local_accuracy": round(correct_total / total_rows, 4) if total_rows else 0.0,
        "local_cost_cents": 0,
        "local_ms": total_ms,
        "tasks": per_task,
        "borrowed": None,
        "borrowed_note": (
            "The Nexus backend eval harness runs LocalSlot and NexusRouteSlot on the same "
            "fixed test rows and stores both sets of numbers. This free notebook only runs "
            "the local model."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train a small local Nexus model for the four small tasks.")
    parser.add_argument("--dataset", default="backend/data/local_ai", help="Dataset folder or manifest.json path.")
    parser.add_argument("--output", default="artifacts/local_ai_run", help="Folder for the result file and model artifact.")
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-0.5B-Instruct", help="Small open instruct model that fits a free T4.")
    parser.add_argument("--epochs", type=float, default=1.0)
    parser.add_argument("--max-steps", type=int, default=80)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--learning-rate", type=float, default=2e-4)
    parser.add_argument("--lora-r", type=int, default=8)
    parser.add_argument("--max-length", type=int, default=768)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--dry-run", action="store_true", help="Check the dataset and print the plan. Do not train.")
    args = parser.parse_args(argv)

    step(1, "Read the clean dataset export")
    folder, manifest, rows = load_dataset(args.dataset)
    counts = {
        task: {split: len(rows[task][split]) for split in ("train", "val", "test")}
        for task in TASKS
    }
    train_rows = [dict(row, task=task) for task in TASKS for row in rows[task]["train"]]
    print(f"Dataset: {folder}")
    print(f"Manifest built at: {manifest.get('built_at') or 'not recorded'}")
    for task in TASKS:
        print(f"  {task}: train {counts[task]['train']} / val {counts[task]['val']} / test {counts[task]['test']}")
    print(f"Total training rows: {len(train_rows)}")
    if not train_rows:
        raise SystemExit("The dataset has no training rows. Build the dataset in the Local AI panel first.")

    output_dir = Path(args.output).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset_dir": str(folder),
        "dataset_built_at": manifest.get("built_at") or "",
        "counts": counts,
        "base_model": args.base_model,
        "trained": False,
        "dry_run": bool(args.dry_run),
        "artifact_path": "",
        "artifact_format": "",
        "gguf_converted": False,
        "eval": None,
        "notes": (
            "Pipeline output only. No model weights are stored in the repository. "
            "Run the Nexus backend eval harness to compare with NexusRoute, then promote only if the rule passes."
        ),
    }

    step(2, "Check the free runtime")
    if args.dry_run:
        print("Dry run: no model will be loaded and no weights will be written.")
        print(f"Base model: {args.base_model}")
        print(f"Plan: LoRA r={args.lora_r}, epochs={args.epochs}, max_steps={args.max_steps}, batch={args.batch_size}x{args.grad_accum}")
        result_path = output_dir / "result.json"
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote plan result: {result_path}")
        return 0

    try:
        import torch
        from peft import LoraConfig, get_peft_model
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            Trainer,
            TrainingArguments,
        )
    except Exception as exc:  # noqa: BLE001 - clear install hint
        print(
            "Missing training packages. On Colab or Kaggle run:\n"
            "  pip install -q transformers peft accelerate torch\n"
            f"Import error: {exc}"
        )
        return 2
    device_name = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Torch {torch.__version__} on {device_name}")
    if device_name == "cpu":
        print("No GPU found. A free Colab or Kaggle T4 GPU is strongly recommended; CPU training will be slow.")

    step(3, "Load the small open instruct model and add LoRA")
    tokenizer = AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    dtype = torch.float16 if device_name == "cuda" else torch.float32
    model = AutoModelForCausalLM.from_pretrained(args.base_model, torch_dtype=dtype, trust_remote_code=True)
    model.config.use_cache = False
    lora = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_r * 2,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    model = get_peft_model(model, lora)
    model.print_trainable_parameters()

    class TokenRows(torch.utils.data.Dataset):
        def __init__(self, items: list[dict[str, Any]]) -> None:
            self.items = items

        def __len__(self) -> int:
            return len(self.items)

        def __getitem__(self, index: int) -> dict[str, Any]:
            text = format_training_text(tokenizer, self.items[index])
            encoded = tokenizer(
                text,
                truncation=True,
                max_length=args.max_length,
                padding=False,
            )
            return {"input_ids": encoded["input_ids"], "attention_mask": encoded["attention_mask"]}

    def collate(batch: list[dict[str, Any]]) -> dict[str, Any]:
        max_len = max(len(item["input_ids"]) for item in batch)
        pad_id = tokenizer.pad_token_id
        input_ids = []
        attention = []
        labels = []
        for item in batch:
            padding = max_len - len(item["input_ids"])
            input_ids.append(item["input_ids"] + [pad_id] * padding)
            attention.append(item["attention_mask"] + [0] * padding)
            labels.append(item["input_ids"] + [-100] * padding)
        return {
            "input_ids": torch.tensor(input_ids, dtype=torch.long),
            "attention_mask": torch.tensor(attention, dtype=torch.long),
            "labels": torch.tensor(labels, dtype=torch.long),
        }

    step(4, "Train the LoRA adapter")
    training_args = TrainingArguments(
        output_dir=str(output_dir / "trainer"),
        num_train_epochs=args.epochs,
        max_steps=args.max_steps,
        per_device_train_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.learning_rate,
        logging_steps=10,
        save_strategy="no",
        report_to=[],
        seed=args.seed,
        fp16=device_name == "cuda",
        remove_unused_columns=False,
    )
    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=TokenRows(train_rows),
        data_collator=collate,
    )
    trainer.train()
    result["trained"] = True

    step(5, "Save the model artifact")
    adapter_dir = output_dir / "adapter"
    model.save_pretrained(str(adapter_dir))
    tokenizer.save_pretrained(str(adapter_dir))
    try:
        merged = model.merge_and_unload()
    except Exception:  # noqa: BLE001 - keep the adapter if merge fails
        merged = model
    merged_dir = output_dir / "merged_model"
    merged.save_pretrained(str(merged_dir))
    tokenizer.save_pretrained(str(merged_dir))
    gguf = try_gguf_converter(merged_dir, output_dir)
    if gguf is not None:
        result["artifact_path"] = str(gguf)
        result["artifact_format"] = "gguf"
        result["gguf_converted"] = True
        print(f"GGUF artifact: {gguf}")
    else:
        result["artifact_path"] = str(merged_dir)
        result["artifact_format"] = "transformers"
        print("GGUF converter not found. Saved the merged model folder instead.")
        print("To make a GGUF later, install llama.cpp and set LLAMA_CPP_CONVERTER=/path/to/convert_hf_to_gguf.py.")

    step(6, "Evaluate on the fixed held-out test rows (local cost = 0)")
    result["eval"] = evaluate_model(merged, tokenizer, rows)
    print(f"Local accuracy: {result['eval']['local_accuracy']} over {result['eval']['total']} test rows")
    print(f"Local time: {result['eval']['local_ms']} ms. Local cost: $0.00.")

    step(7, "Write the result file")
    result_path = output_dir / "result.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Result file: {result_path}")
    print(f"Model artifact: {result['artifact_path']}")
    print(
        "\nNext: copy the artifact to the Nexus server, set it as the Local AI model path, "
        "run the backend eval harness against NexusRoute, and promote only if the rule passes."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
