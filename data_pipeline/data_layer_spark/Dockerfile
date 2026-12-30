# =============================================================================
# [Spark]
# - 308-spark의 Workbench / Executor가 동일 이미지 사용
# - Spark + Hadoop + Java + Python 기반
# - Iceberg / PostgreSQL JDBC만 추가
# - Spark 설정과 HDFS 설정은 Helm에서 주입
# =============================================================================

FROM apache/spark:3.5.9-scala2.12-java17-python3-ubuntu

# Spark 명령어를 PATH에 추가
ENV PATH=/opt/spark/bin:${PATH}

# Iceberg Spark Runtime
# → Spark 3.5 + Scala 2.12 호환
ADD --checksum=sha256:94b8e36fc329f0293d44ba9e01b784a56e9501affec1842d898144c51f6e486a --chmod=644 \
    https://repo1.maven.org/maven2/org/apache/iceberg/iceberg-spark-runtime-3.5_2.12/1.11.0/iceberg-spark-runtime-3.5_2.12-1.11.0.jar \
    /opt/spark/jars/

# PostgreSQL JDBC
# → Iceberg JDBC Catalog(PostgreSQL) 접속
ADD --checksum=sha256:6e0e4cc2d8cae902084f8a2b18728b073a6fd9d1f87c9d8bff8f298c18185b93 --chmod=644 \
    https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.13/postgresql-42.7.13.jar \
    /opt/spark/jars/