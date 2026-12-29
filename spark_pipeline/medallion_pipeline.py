"""PySpark medallion pipeline for OHLCV candle data.

Input CSV columns:
symbol, timestamp, open, high, low, close, volume

Writes:
  Bronze: raw rows with ingestion metadata
  Silver: typed, validated and deduplicated candles
  Gold: daily OHLCV aggregates per symbol

This module is intentionally separate from the FastAPI runtime so Spark can be
run as a batch job on a local Spark installation or Databricks.
"""
from __future__ import annotations

import argparse
from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import DoubleType, StringType, TimestampType


REQUIRED_COLUMNS = ["symbol", "timestamp", "open", "high", "low", "close", "volume"]


def read_source(spark: SparkSession, input_path: str) -> DataFrame:
    return spark.read.option("header", True).option("inferSchema", False).csv(input_path)


def build_bronze(source: DataFrame) -> DataFrame:
    missing = [c for c in REQUIRED_COLUMNS if c not in source.columns]
    if missing:
        raise ValueError(f"Missing required source columns: {', '.join(missing)}")
    return source.select(*[F.col(c).cast(StringType()).alias(c) for c in REQUIRED_COLUMNS]) \
        .withColumn("_ingested_at", F.current_timestamp()) \
        .withColumn("_source_file", F.input_file_name())


def build_silver(bronze: DataFrame) -> DataFrame:
    typed = (bronze
        .withColumn("symbol", F.upper(F.trim("symbol")))
        .withColumn("event_time", F.to_timestamp("timestamp"))
        .withColumn("open", F.col("open").cast(DoubleType()))
        .withColumn("high", F.col("high").cast(DoubleType()))
        .withColumn("low", F.col("low").cast(DoubleType()))
        .withColumn("close", F.col("close").cast(DoubleType()))
        .withColumn("volume", F.col("volume").cast(DoubleType()))
        .drop("timestamp"))

    valid = typed.filter(
        F.col("symbol").isNotNull() & (F.length("symbol") > 0)
        & F.col("event_time").isNotNull()
        & F.col("open").isNotNull() & F.col("high").isNotNull()
        & F.col("low").isNotNull() & F.col("close").isNotNull()
        & F.col("volume").isNotNull()
        & (F.col("volume") >= 0)
        & (F.col("high") >= F.col("low"))
        & (F.col("high") >= F.col("open"))
        & (F.col("high") >= F.col("close"))
        & (F.col("low") <= F.col("open"))
        & (F.col("low") <= F.col("close"))
    )

    # Keep the latest ingested record for each symbol and candle timestamp.
    w = Window.partitionBy("symbol", "event_time").orderBy(F.col("_ingested_at").desc())
    return (valid.withColumn("_row_num", F.row_number().over(w))
        .filter(F.col("_row_num") == 1)
        .drop("_row_num"))


def build_gold(silver: DataFrame) -> DataFrame:
    return (silver
        .withColumn("trade_date", F.to_date("event_time"))
        .groupBy("symbol", "trade_date")
        .agg(
            F.min_by("open", "event_time").alias("open"),
            F.max("high").alias("high"),
            F.min("low").alias("low"),
            F.max_by("close", "event_time").alias("close"),
            F.sum("volume").alias("volume"),
            F.count(F.lit(1)).alias("candle_count"),
        )
        .withColumn("price_change", F.col("close") - F.col("open"))
        .withColumn(
            "daily_return_pct",
            F.when(F.col("open") != 0, F.round((F.col("close") - F.col("open")) / F.col("open") * 100, 4))
        )
    )


def write_layer(df: DataFrame, path: str, fmt: str = "parquet") -> None:
    writer = df.write.mode("overwrite")
    if fmt == "delta":
        writer.format("delta").save(path)
    else:
        writer.format("parquet").save(path)


def run_pipeline(input_path: str, output_path: str, fmt: str = "parquet") -> None:
    spark = SparkSession.builder.appName("CryptoCandleMedallionPipeline").getOrCreate()
    try:
        bronze = build_bronze(read_source(spark, input_path))
        silver = build_silver(bronze)
        gold = build_gold(silver)
        write_layer(bronze, f"{output_path}/bronze/candles", fmt)
        write_layer(silver, f"{output_path}/silver/candles", fmt)
        write_layer(gold, f"{output_path}/gold/daily_market_summary", fmt)
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Input OHLCV CSV path")
    parser.add_argument("--output", required=True, help="Output root path")
    parser.add_argument("--format", choices=["parquet", "delta"], default="parquet")
    args = parser.parse_args()
    run_pipeline(args.input, args.output, args.format)


if __name__ == "__main__":
    main()
