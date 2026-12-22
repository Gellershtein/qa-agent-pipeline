"""Evals: measure how well the agent pipeline behaves on a fixed set of cases.

A case (`model`) is run through the agents (`runner`), checked by deterministic checks (`checks`), optionally
scored by a judge (`judge`), turned into pass/fail by thresholds (`gate`) and written up (`report`).
This package re-exports the public entry points; it never changes the pipeline it measures.
"""
from .gate import GateReport, Thresholds, evaluate_gate
from .model import CATEGORIES, Case, cases_hash, load_cases, load_core
from .report import markdown, metrics, save, wilson_interval
from .runner import CaseResult, run_case, run_eval, run_suite

__all__ = [
    "CATEGORIES", "Case", "CaseResult", "GateReport", "Thresholds", "cases_hash", "evaluate_gate", "load_cases",
    "load_core", "markdown", "metrics", "run_case", "run_eval", "run_suite", "save", "wilson_interval",
]
