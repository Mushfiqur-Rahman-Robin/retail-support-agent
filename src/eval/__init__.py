"""Evaluation harness package (EVL-1, FR-20, SPEC Section 16)."""

from src.eval.harness import (
    MAX_COST_PER_MESSAGE_USD,
    REPORT_PATH,
    CaseError,
    CaseResult,
    EvaluationConfigError,
    Evaluator,
    run_evaluation,
)

__all__ = [
    "MAX_COST_PER_MESSAGE_USD",
    "REPORT_PATH",
    "CaseError",
    "CaseResult",
    "EvaluationConfigError",
    "Evaluator",
    "run_evaluation",
]
