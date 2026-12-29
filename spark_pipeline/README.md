# PySpark Medallion Pipeline

A standalone batch ETL extension for the Crypto Analyzer project. It demonstrates a Spark-based ingestion and transformation path over OHLCV candle data.

## Architecture

- **Bronze**: preserves source fields as strings and adds ingestion timestamp and source-file metadata.
- **Silver**: casts typed columns, normalises symbols, rejects invalid timestamps and impossible OHLC/volume records, and deduplicates by symbol + candle timestamp.
- **Gold**: aggregates daily OHLCV metrics by symbol, including daily price change and percentage return.

## Run locally

Requires Java 11 or 17 and Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r spark_pipeline/requirements.txt
spark-submit spark_pipeline/medallion_pipeline.py \
  --input spark_pipeline/sample_candles.csv \
  --output ./spark-output
```

To write Delta format, use `--format delta` in an environment with a compatible Delta Lake runtime configured. Databricks clusters provide the Spark runtime; configure the target storage path and permissions for the workspace.

## Databricks adaptation

Import `medallion_pipeline.py` into a Databricks Repo or package it as a job task. Set the input and output paths to governed cloud storage locations. A production Databricks deployment should add Unity Catalog permissions, schema enforcement/evolution policy, incremental ingestion/checkpointing, structured logging, data-quality metrics and job retry/alert configuration.

## Data quality rules

- Required columns must exist.
- Symbol and timestamp must be populated.
- OHLC values must be numeric and internally consistent.
- Volume must be non-negative.
- Duplicate symbol/timestamp rows are reduced to the latest ingested record.

## Scope and limitations

This is a portfolio engineering extension, not a claim that the existing API is now Spark-powered. It uses a batch CSV source and Parquet by default. Delta output is optional and requires a compatible Delta runtime. It does not claim a live exchange feed, production Databricks deployment or Unity Catalog integration.
