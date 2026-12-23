#!/usr/bin/env bash
# Local Spark reads the same Iceberg snapshots as the standalone runner

set -euo pipefail

: "${SPARK_HOME:?Set SPARK_HOME to the Spark 4.1 installation}"
: "${ICEBERG_JAR:?Set ICEBERG_JAR to the Iceberg runtime jar for Spark 4.1 and Scala 2.13}"
: "${SQLITE_JAR:?Set SQLITE_JAR to the SQLite JDBC jar}"
home="$(cd "${ONTOLOGY_SPARK_TEST_HOME:-.ontology}" && pwd -P)"
test -f "$home/catalog.db" || { echo "Seed the local examples before starting Spark" >&2; exit 1; }

unset SPARK_REMOTE
export SPARK_LOCAL_IP=127.0.0.1
cd "$home"
exec "$SPARK_HOME/bin/spark-submit" --master 'local[2]' \
  --jars "$ICEBERG_JAR,$SQLITE_JAR" \
  --class org.apache.spark.sql.connect.service.SparkConnectServer \
  --conf spark.driver.bindAddress=127.0.0.1 \
  --conf spark.connect.grpc.binding.address=127.0.0.1 \
  --conf spark.connect.grpc.binding.port=16591 \
  --conf spark.sql.shuffle.partitions=2 \
  --conf spark.ui.enabled=false \
  --conf spark.sql.catalog.local=org.apache.iceberg.spark.SparkCatalog \
  --conf spark.sql.catalog.local.type=jdbc \
  --conf "spark.sql.catalog.local.uri=jdbc:sqlite:$home/catalog.db" \
  --conf spark.sql.catalog.local.jdbc.schema-version=V1 \
  --conf "spark.sql.catalog.local.warehouse=file://$home/warehouse" spark-internal
