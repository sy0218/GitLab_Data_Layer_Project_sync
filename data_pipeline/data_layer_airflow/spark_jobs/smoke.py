# ===============================================
# [308-spark 스모크 테스트]
#   - 카탈로그(303 JDBC) · 데이터 파일(301 HDFS) · executor 파드 생성을 한 번에 검증한다
#   - 끝나면 테이블을 PURGE 로 지워 HDFS 를 원래대로 돌린다
#
# kubectl -n data-layer exec deploy/spark-workbench -- spark-submit /opt/spark/jobs/smoke.py
# ===============================================
from pyspark.sql import SparkSession

CATALOG = "cdm"  # 308-spark values.catalog 와 같아야 한다

spark = SparkSession.builder.appName("smoke").getOrCreate()

# 1. 카탈로그 — pyiceberg(307)가 만든 네임스페이스가 그대로 보여야 한다 (처음이면 빈 목록)
spark.sql(f"SHOW NAMESPACES IN {CATALOG}").show()

# 2. 쓰기·읽기 — 메타데이터는 드라이버가 Postgres 에, 데이터 파일은 executor 가 HDFS 에 쓴다
spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {CATALOG}.smoke")
spark.sql(f"CREATE TABLE IF NOT EXISTS {CATALOG}.smoke.t (id BIGINT) USING iceberg")
spark.range(10).writeTo(f"{CATALOG}.smoke.t").append()
print("rows =", spark.table(f"{CATALOG}.smoke.t").count())  # 10

# 3. 정리
spark.sql(f"DROP TABLE {CATALOG}.smoke.t PURGE")
spark.sql(f"DROP NAMESPACE {CATALOG}.smoke")
spark.stop()
