"""Own free AI pipeline: dataset, eval, local task slot and promotion."""

from app.services.local_ai.dataset import (
    build_dataset,
    dataset_stats,
    default_data_dir,
    load_split_rows,
    scrub_text,
)
from app.services.local_ai.eval import promotion_passed, run_eval
from app.services.local_ai.service import (
    promote_local_model,
    revert_local_model,
    run_task_for_user,
    update_local_ai_settings,
)
from app.services.local_ai.store import (
    LocalAiError,
    LocalAiEvalStore,
    read_local_ai_settings,
    task_status,
    write_local_ai_settings,
)
from app.services.local_ai.tasks import TASKS, TASK_TITLES, parse_label

__all__ = [
    "LocalAiError",
    "LocalAiEvalStore",
    "TASK_TITLES",
    "TASKS",
    "build_dataset",
    "dataset_stats",
    "default_data_dir",
    "load_split_rows",
    "parse_label",
    "promote_local_model",
    "promotion_passed",
    "read_local_ai_settings",
    "revert_local_model",
    "run_eval",
    "run_task_for_user",
    "scrub_text",
    "task_status",
    "update_local_ai_settings",
    "write_local_ai_settings",
]
