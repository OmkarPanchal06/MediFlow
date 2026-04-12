# MediFlow Cloud Dashboard Deployment (Hugging Face / Render)
FROM python:3.10-slim

WORKDIR /app

# Install system dependencies for DuckDB/Pandas
RUN apt-get update && apt-get install -y \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copy local code
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY . .

# Environment variables for S3 access
# These should be injected by the hosting provider (HF Secrets)
# AWS_ACCESS_KEY_ID
# AWS_SECRET_ACCESS_KEY
# MEDIFLOW_HMAC_SECRET

EXPOSE 8050

# Launch the Dash app
# Note: At startup, the app loads CSVs from results_dir. 
# We add a small logic to sync from S3 at boot if AWS_ACCESS_KEY is present.
CMD ["python", "4_visualization/app.py"]
