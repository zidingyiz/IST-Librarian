"""CLI for the experimental Query Schema V2 pipeline."""

from __future__ import annotations

from kb import CONDUCTIVITY_INDEX_DIR, Settings, load_index
from query_schema_v2 import QueryState
from v2_pipeline import run_v2_turn


def main() -> None:
    settings = Settings.from_env()
    manifest, vectors = load_index(CONDUCTIVITY_INDEX_DIR)
    state = QueryState()
    print("Query Schema V2，输入 exit 退出。")
    while True:
        question = input("\n你：").strip()
        if question.casefold() in {"exit", "quit", "退出"}:
            break
        answer, state, plan, _ = run_v2_turn(
            question, state, manifest, vectors, settings
        )
        print(f"\nSchema：{plan.to_dict()}")
        print(f"\n助手：{answer}")


if __name__ == "__main__":
    main()
