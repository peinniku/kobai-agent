"""生成した評価データ（docs/m7_evaluation.md §3.1）：生成器と採点がかみ合い、記録した読み取りで再現できる。"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from dataclasses import replace

from app.domain.loader import load_world
from app.eval import extraction
from app.eval.generated import FORMATS, generate

WORLD = load_world()
CASES = generate(WORLD)


def test_dataset_follows_last_years_format_mix() -> None:
    quotes = [q for c in CASES for q in c.quotes]
    assert len(quotes) == 100 and Counter(q.format for q in quotes) == Counter(FORMATS)
    assert generate(WORLD) == CASES  # 種が固定で、毎回同じ


def _run(cases: list, oracle: bool) -> dict:
    args = argparse.Namespace(model=None, no_escalate=False, mode="live" if oracle else "replay", record=False,
                              oracle=oracle, only=None, pause=0.0)  # fmt: skip
    world = replace(WORLD, cases=cases, fixtures=[], incidents=[])
    return extraction.summarize(asyncio.run(extraction.run(args, world=world, kind="generated")))


def test_ideal_reader_scores_everything_correct() -> None:
    s = _run(CASES, oracle=True)
    assert (s["key_all_correct"], s["silent_errors"], s["cases_ok"]) == (100, 0, len(CASES))


def test_recorded_readings_reproduce_the_first_cases() -> None:
    """CI では最初の 4 案件だけ（全 100 通は手元で：uv run python -m app.eval.generated）。"""
    s = _run(CASES[:4], oracle=False)
    assert s["silent_errors"] == 0 and s["cases_ok"] == 4 and s["key_all_correct"] == s["documents"]
