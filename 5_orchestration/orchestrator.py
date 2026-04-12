from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional, Callable

# Correctly import from core.config
sys.path.append(str(Path(__file__).parent.parent))
import core.config as config

# Provide a default for sys.executable
PYTHON_EXE: str = sys.executable or "python"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(config.DIR_LOGS / "pipeline.log"),
    ],
)
log = logging.getLogger("MediFlow_Orchestrator")


def define_steps(python_exe: str, args: argparse.Namespace) -> List[Dict[str, Any]]:
    """Factory for generating dependency-ordered pipeline steps.

    Args:
        python_exe: Path to the current Python interpreter.
        args: Command-line arguments containing cloud/local flags.

    Returns:
        A list of step definitions ready for execution.
    """
    is_cloud: bool = getattr(args, "cloud", False)
    
    # Resolve paths via config helper
    path_curated = config.get_path("curated", is_cloud)
    path_results = config.get_path("results", is_cloud)
    path_audit   = config.get_path("audit", is_cloud)
    
    return [
        {
            "name":       "compliance_tests",
            "cmd":        [python_exe, "-m", "pytest", "tests/test_compliance.py"],
            "depends_on": [],
            "retries":    0,
            "timeout_s":  60,
        },
        {
            "name":       "data_generation",
            "cmd":        [python_exe, "1_data_generation/generate_synthetic_data.py",
                           "--records", "1000", "--output", str(config.DIR_RAW)],
            "depends_on": ["compliance_tests"],
            "retries":    1,
            "sla_check":  lambda: _check_file_exists(str(config.DIR_RAW / "synthetic_patient_data.csv")),
            "timeout_s":  120,
        },
        {
            "name":       "etl_pipeline",
            "cmd":        [python_exe, f"{config.BASE_DIR}/2_etl_pipeline/etl_pipeline.py",
                           "--input", str(config.DIR_RAW / "synthetic_patient_data.csv"),
                           "--output", path_curated,
                           "--audit-log", path_audit],
            "depends_on": ["data_generation"],
            "retries":    2,
            "sla_check":  lambda: _check_parquet_exists(str(config.DIR_CURATED_LOCAL) if not is_cloud else path_curated),
            "timeout_s":  300,
        },
        {
            "name":       "analytics",
            "cmd":        [python_exe, f"{config.BASE_DIR}/3_analytics/analytics.py",
                           "--curated", path_curated,
                           "--results", path_results],
            "depends_on": ["etl_pipeline"],
            "retries":    1,
            "sla_check":  lambda: _check_file_exists(str(config.DIR_RESULTS_LOCAL / "overall_kpis.csv") if not is_cloud else path_results + "overall_kpis.csv"),
            "timeout_s":  120,
        },
        {
            "name":       "predictive_modeling",
            "cmd":        [python_exe, f"{config.BASE_DIR}/7_predictive_modeling/train_model.py"],
            "depends_on": ["etl_pipeline"],
            "retries":    1,
            "sla_check":  lambda: _check_file_exists(str(config.BASE_DIR / "data/models/readmission_model.joblib")),
            "timeout_s":  300,
        },
        {
            "name":       "dq_report",
            "cmd":        [python_exe, f"{config.BASE_DIR}/3_analytics/dq_report.py"],
            "depends_on": ["analytics"],
            "retries":    0,
            "timeout_s":  60,
        },
    ]


def _check_file_exists(path: str) -> Tuple[bool, str]:
    """SLA Helper: Verifies existence of a critical output file."""
    exists = Path(path).exists() if not path.startswith("s3://") else True # TODO: real S3 check
    return exists, f"{'OK' if exists else 'MISSING'}: {path}"


def _check_parquet_exists(path: str) -> Tuple[bool, str]:
    """SLA Helper: Verifies existence of Parquet partitions."""
    if path.startswith("s3://"):
        return True, f"S3: {path} (Presumed OK)"
        
    p = Path(path)
    ok = len(list(p.rglob("*.parquet"))) > 0 if p.exists() else False
    return ok, f"{'OK' if ok else 'MISSING'}: Parquet artifacts in {path}"


def send_alert(step_name: str, status: str, detail: str) -> None:
    """Dispatches real-time alerts to Slack/Discord or logs based on environment."""
    webhook = os.environ.get("SLACK_WEBHOOK_URL")
    if webhook:
        import urllib.request
        payload = json.dumps({"text": f"🚨 [MediFlow Notification] *{step_name}* {status}: {detail}"}).encode()
        req = urllib.request.Request(webhook, data=payload, headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=5)
        except Exception as e:
            log.warning("Alert dispatch failed: %s", e)
    else:
        log.info("[Pipeline Alert] %s: %s (%s)", status, step_name, detail)


def run_pipeline(steps: List[Dict[str, Any]], target_step: Optional[str] = None, dry_run: bool = False) -> None:
    """Executes the pipeline dependency graph.

    Args:
        steps: Defined pipeline steps.
        target_step: Optional single step to execute.
        dry_run: If True, only log intent without execution.
    """
    completed = set()
    failed    = set()

    active_steps = steps if not target_step else [s for s in steps if s["name"] == target_step]
    
    for step in active_steps:
        # Dependency check
        unmet = [d for d in step.get("depends_on", []) if d not in completed and d not in failed]
        if unmet and not target_step:
            log.error("Step '%s' blocked by unmet dependencies: %s", step["name"], unmet)
            failed.add(step["name"])
            continue

        log.info("--- Executing Step: %s ---", step["name"])
        if dry_run:
            log.info("[DRY RUN] Command: %s", " ".join(step["cmd"]))
            completed.add(step["name"])
            continue

        # Execute with retry logic
        success = False
        for attempt in range(step.get("retries", 0) + 1):
            if attempt > 0:
                time.sleep(2 ** attempt)
                log.info("Retry attempt %d for %s...", attempt, step["name"])

            res = subprocess.run(step["cmd"], check=False)
            if res.returncode == 0:
                # SLA Check
                if "sla_check" in step:
                    ok, msg = step["sla_check"]()
                    if not ok:
                        log.error("SLA Violation: %s", msg)
                        continue
                success = True
                break
            log.error("Step failed with exit code %d", res.returncode)

        if success:
            completed.add(step["name"])
            send_alert(step["name"], "SUCCESS", "Step finalized.")
        else:
            failed.add(step["name"])
            send_alert(step["name"], "FAILURE", "Execution failed after retries.")

    if failed:
        log.error("Pipeline Finalized with Failures: %s", failed)
        sys.exit(1)
    log.info("Pipeline Execution Succeeded.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MediFlow Cloud Professional Pipeline Runner")
    parser.add_argument("--step", help="Execute specific unit by name")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--cloud", action="store_true", help="Toggle cloud-native storage mode")
    parser.add_argument("--bucket", default=config.S3_BUCKET)
    args = parser.parse_args()

    if args.cloud:
        log.info("CLOUD MODE ACTIVE | Target: s3://%s", args.bucket)

    # Dynamic step generation
    pipeline_steps = define_steps(PYTHON_EXE, args)
    run_pipeline(pipeline_steps, target_step=args.step, dry_run=args.dry_run)
