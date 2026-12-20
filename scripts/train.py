"""Reproduce the model artifacts end to end: ETL -> training -> evaluation report and figures.

    python scripts/train.py            # full pipeline (about 3-4 minutes on a laptop CPU)
    python scripts/train.py --skip-etl # reuse data/processed

Outputs: machine_learning/artifacts/<version>/ + registry.json, reports/metrics/training_report.json,
reports/model_evaluation.md and reports/figures/*.png. Seeds are fixed (42); TensorFlow on CPU may still differ
in the last decimals between machines, which is why the report quotes bootstrap intervals.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

from machine_learning.evaluation import report  # noqa: E402
from machine_learning.preprocessing import etl  # noqa: E402
from machine_learning.training import train  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-etl", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not args.skip_etl:
        etl.run()
    result = train.train_all()
    report.build(result)
