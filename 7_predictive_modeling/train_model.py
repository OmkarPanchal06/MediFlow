"""
MediFlow Global — Clinical Intelligence (Model Training)
========================================================
Trains a Random Forest classifier to predict 30-day readmission risk.
Features: Age, Gender, Department, LOS, SES Index.
"""

import logging
import os
import sys
import json
from datetime import datetime
from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import classification_report, roc_auc_score

# Correctly import from core.config
sys.path.append(str(Path(__file__).parent.parent))
import core.config as config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("MediFlow_AI")

MODELS_DIR = config.BASE_DIR / "data/models"

def train_readmission_model() -> None:
    """End-to-end training pipeline for the clinical risk model."""
    log.info("Starting Clinical Intelligence training sequence...")
    
    # 1. Load data from Curated Zone
    curated_path = Path(config.get_path("curated"))
    parquet_files = list(curated_path.rglob("*.parquet"))
    
    if not parquet_files:
        log.error("Training Aborted: No clinical records found in Silver Zone.")
        return
        
    df = pd.concat([pd.read_parquet(f) for f in parquet_files])
    log.info("Loaded %d records for training.", len(df))

    # 2. Feature Engineering
    features = ["age", "gender", "department", "length_of_stay", "socioeconomic_status_index"]
    target = "readmitted_30days"
    
    X = df[features].copy()
    y = df[target]
    
    # Encode categorical features
    encoders = {}
    for col in ["gender", "department"]:
        le = LabelEncoder()
        X[col] = le.fit_transform(X[col])
        encoders[col] = le
        log.debug("Encoded feature '%s': %s", col, le.classes_)

    # 3. Model Training
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    
    # We use RandomForest for better non-linear capture of LOS/Age/SES interactions
    model = RandomForestClassifier(n_estimators=100, max_depth=10, random_state=42)
    model.fit(X_train, y_train)
    
    # 4. Evaluation
    y_pred = model.predict(X_test)
    y_prob = model.predict_proba(X_test)[:, 1]
    
    auc = roc_auc_score(y_test, y_prob)
    log.info("Model Performance | AUC-ROC: %.3f", auc)
    log.info("\n%s", classification_report(y_test, y_pred))

    # 5. Export Model Pack
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    
    model_data = {
        "model": model,
        "encoders": encoders,
        "features": features,
        "metadata": {
            "trained_at": datetime.utcnow().isoformat(),
            "records_used": len(df),
            "auc_roc": round(auc, 4),
            "version": "1.0.0"
        }
    }
    
    model_file = MODELS_DIR / "readmission_model.joblib"
    joblib.dump(model_data, model_file)
    
    log.info("Professional Clinical Model exported to %s", model_file)


if __name__ == "__main__":
    train_readmission_model()
