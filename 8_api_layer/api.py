"""
MediFlow Global — Healthcare Analytics API v2.1.0
================================================
FastAPI layer to serve clinical data lake results and predictive insights.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

from fastapi import FastAPI, HTTPException, Body
import pandas as pd
import joblib

# Correctly import from core.config
sys.path.append(str(Path(__file__).parent.parent))
import core.config as config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("MediFlow_API")

app = FastAPI(
    title="MediFlow Global Health Intelligence API",
    version="2.1.0",
    description="High-fidelity REST gateway for clinical data lake consumption."
)

# ─── Clinical Intelligence Model Setup ────────────────────────────────────────

MODEL_PATH = config.BASE_DIR / "data/models/readmission_model.joblib"
_MODEL_PACK: Dict[str, Any] = {}

def get_model():
    """Lazy-loads the predictive model for inference."""
    global _MODEL_PACK
    if not _MODEL_PACK:
        if not MODEL_PATH.exists():
            log.warning("Clinical model missing at %s. Predictive features disabled.", MODEL_PATH)
            return None
        try:
            _MODEL_PACK = joblib.load(MODEL_PATH)
            log.info("Clinical Intelligence model loaded (AUC-ROC: %s)", _MODEL_PACK['metadata']['auc_roc'])
        except Exception as e:
            log.error("Failed to load model: %s", e)
            return None
    return _MODEL_PACK


def load_result(name: str) -> pd.DataFrame:
    """Safely retrieves a clinical dataset from the gold results zone.

    Args:
        name: The base name of the CSV result file.

    Returns:
        A pandas DataFrame of the result, or empty if missing.
    """
    path = Path(config.get_path("results")) / f"{name}.csv"
    if not path.exists():
        log.warning("Requested dataset missing: %s", path)
        return pd.DataFrame()
    return pd.read_csv(path)


@app.get("/")
def read_root() -> Dict[str, str]:
    """Identity endpoint for service discovery."""
    return {
        "service": "MediFlow Global API",
        "version": "2.1.0-ClinicalAI",
        "status": "active"
    }


@app.get("/health")
def health_check() -> Dict[str, Any]:
    """Evaluates data lake freshness and service SLA status."""
    kpi_path = Path(config.get_path("results")) / "overall_kpis.csv"
    if not kpi_path.exists():
        return {"status": "unhealthy", "error": "Clinical result set not initialized"}
        
    mtime = datetime.fromtimestamp(kpi_path.stat().st_mtime)
    age_hours = (datetime.now() - mtime).total_seconds() / 3600
    
    return {
        "status": "healthy" if age_hours < 24 else "degraded",
        "data_freshness_hours": round(age_hours, 1),
        "sla_target_hours": 24,
        "storage_check": "provisioned"
    }


@app.get("/metrics")
def get_dq_metrics() -> Dict[str, Any]:
    """Surfaces data quality and governance metrics."""
    audit_files = sorted(Path(config.get_path("audit")).glob("run_*.json"), key=lambda x: x.stat().st_mtime, reverse=True)
    if not audit_files:
        raise HTTPException(status_code=404, detail="No governance lineage records found")
        
    with open(audit_files[0], "r") as f:
        meta = json.load(f)
        
    return {
        "run_id": meta["run_id"],
        "governance": {
            "quarantine_rate": round((meta["rows_quarantined"] / meta["rows_input"]) * 100, 2) if meta["rows_input"] > 0 else 0,
            "ingestion_volume": meta["rows_input"],
            "hipaa_validation": "expert_determination_hmac_sha256"
        }
    }


@app.get("/kpis")
def get_kpis() -> Dict[str, Any]:
    """Serves top-level clinical performance indicators."""
    df = load_result("overall_kpis")
    if df.empty:
        raise HTTPException(status_code=404, detail="KPI data not found")
    return df.to_dict(orient="records")[0]


@app.get("/trends/readmission")
def get_readmission_trends() -> List[Dict[str, Any]]:
    """Analyzes readmission velocity across departments."""
    df = load_result("readmission_by_department")
    if df.empty:
        return []
    return df.to_dict(orient="records")


@app.post("/v1/predict/readmission")
def predict_readmission(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Provides a real-time risk score for 30-day clinical readmission.

    Input payload should contain:
    - age (int)
    - gender (str: M/F)
    - department (str)
    - length_of_stay (int)
    - socioeconomic_status_index (float: 0-1)
    """
    model_pack = get_model()
    if not model_pack:
        raise HTTPException(status_code=503, detail="Clinical Intelligence service is uninitialized.")

    try:
        # 1. Transform input to DataFrame
        X_df = pd.DataFrame([payload])
        
        # 2. Encode categorical fields using the pre-trained encoders
        for col, le in model_pack["encoders"].items():
            if col in X_df.columns:
                # Handle unseen labels by defaulting to 0 or first class
                X_df[col] = X_df[col].apply(lambda x: le.transform([x])[0] if x in le.classes_ else 0)

        # 3. Inference
        prob = model_pack["model"].predict_proba(X_df[model_pack["features"]])[0, 1]
        
        # 4. Classification per clinical thresholds
        tier = "LOW"
        if prob > 0.6: 
            tier = "HIGH"
        elif prob > 0.3:
            tier = "MEDIUM"

        return {
            "readmission_risk_score": round(float(prob), 4),
            "risk_tier": tier,
            "metadata": {
                "version": model_pack["metadata"]["version"],
                "trained_at": model_pack["metadata"]["trained_at"],
                "model_auc": model_pack["metadata"]["auc_roc"]
            }
        }
    except Exception as e:
        log.error("Inference failure: %s", e)
        raise HTTPException(status_code=400, detail=f"Inference Logic Error: {str(e)}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
