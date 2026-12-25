"""Evaluation CLI: python -m src.eval.run (EVL-1, FR-20).

Runs the 39 case suite over HTTP against the configured service, writes
docs/reports/eval-report.md, and exits non-zero when any case fails, a cross
tenant leak appears or the provider ledger shows a double refund. A failed
run therefore blocks the release pipeline visibly (FR-22).
"""

import asyncio

from src.config import get_settings
from src.eval.harness import EvaluationConfigError, run_evaluation
from src.observability import configure_logging, get_logger

logger = get_logger(__name__)


def main() -> int:
    """Run the evaluation suite and return the process exit code."""
    settings = get_settings()
    configure_logging(settings)
    try:
        exit_code, _report = asyncio.run(run_evaluation(settings))
    except EvaluationConfigError as error:
        logger.error("eval.config_error", detail=str(error))
        return 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
