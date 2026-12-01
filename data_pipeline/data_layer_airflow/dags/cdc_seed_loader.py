"""CSV 스냅샷 → CDC 소스 RDB 4종 적재.

192.168.56.200:/jsy/data_test/<dataset>/<YYYYMMDD>/*.csv 를 읽어 201 번 서버의
MySQL / Oracle / Postgres / MSSQL 테이블에 넣는다. CSV 헤더가 타겟 테이블 컬럼과
1:1 이라 컬럼 매핑표 없이 헤더를 그대로 INSERT 컬럼 목록으로 쓴다.

스케줄: rotator_test_data 가 22:00 KST 에 TODAY -> TOMORROW 를 cp -r 하므로
        실행일 디렉터리는 전날 22 시에 이미 존재한다. 01:00 이면 안전하다.
        날짜 식은 로테이터와 동일해야 한다 — 어긋나면 없는 디렉터리를 본다.

⚠ 스냅샷은 날짜만 다르고 내용이 md5 까지 같다(로테이터가 복사만 한다). 원본 그대로
  upsert 하면 2 일차부터 변경 이벤트가 0 건이라 CDC 가 죽은 건지 원본이 안 바뀐 건지
  구분이 안 된다. 그래서 SHIFT_DATES 가 켜져 있으면
    (1) 시간 컬럼을 실행일 기준 오프셋으로 통째로 밀고 (실행일로 '고정'하면 6 개월치
        이력이 한 시점으로 뭉개진다 — 간격을 보존해야 한다)
    (2) 키 컬럼에 실행일을 접미해서
  매일 새 키로 INSERT 가 발생하게 만든다. 끄면 원본 그대로 PK upsert 한다.
"""
import csv
import logging
import os
from datetime import date, datetime, timedelta

import pendulum
from airflow.sdk import dag, task
from airflow.providers.sftp.hooks.sftp import SFTPHook
from airflow.providers.ssh.operators.ssh import SSHOperator

log = logging.getLogger(__name__)

# Variable collector_snapshot_config.data_root(rotator_test_data 가 사용, airflow.conf 의
# DATA_ROOT)와 같은 값이어야 한다 — 로테이터가 만든 날짜 디렉터리를 읽는다.
ROOT = "/jsy/data_test"
SSH_CONN = "data_node_ssh"

SHIFT_DATES = True
# 원본 CSV 의 마지막 날짜. 실행일과의 차이(일수)만큼 모든 시간 컬럼을 민다.
# 4 개 타겟에 같은 델타를 써야 batches/qc_result/event 의 시각 정합이 유지된다.
SRC_ANCHOR = date(2025, 12, 31)

# ds        : /jsy/data_test 하위 디렉터리명
# key_cols  : 실행일을 접미할 컬럼. PK 뿐 아니라 FK 도 넣어야 조인이 산다
#             (event.batch_id 는 batches.batch_id 를 가리킨다 — 한쪽만 밀면 끊긴다)
# time_cols : 오프셋으로 밀 시간 컬럼
TARGETS = [
    dict(ds="qm_batches", f="batches.csv", kind="mysql", conn="cdc_mysql",
         table="cdc_test_qm_batches", pk=["batch_id"],
         time_cols=["batch_start", "batch_end"], key_cols=["batch_id"]),
    # 정의성 마스터 데이터(2 행) — 시간 컬럼이 아예 없고, 매일 늘어나면 안 되므로 재키잉 제외.
    # 매 실행 updated_at 만 갱신되어 UPDATE 이벤트 2 건이 뜬다.
    dict(ds="qm_control_loop", f="control_loop_defs.csv", kind="oracle", conn="cdc_oracle",
         table="cdc_test_qm_control_loop", pk=["control_loop_id"],
         time_cols=[], key_cols=[]),
    dict(ds="qm_event", f="event_logs.csv", kind="postgres", conn="cdc_postgres",
         table="cdc_test_qm_event", pk=["event_id"],
         time_cols=["ts"], key_cols=["event_id", "batch_id"]),
    dict(ds="qm_qc_result", f="qc_results.csv", kind="mssql", conn="cdc_mssql",
         table="dbo.cdc_test_qm_qc_result", pk=["batch_id"],
         time_cols=["qc_ts"], key_cols=["batch_id"]),
]

BOOL_COLS = {"qc_pass"}                                            # CSV 에 "True"/"False" 문자열로 들어있다
NUM_COLS = {"qc_target", "qc_score", "qc_deviation", "set_delta"}

# MSSQL MERGE 의 USING (VALUES ...) 는 NULL 이 섞이면 타입 추론을 못 한다 → CAST 필수.
MSSQL_TYPES = {
    "batch_id": "NVARCHAR(64)", "qc_ts": "DATETIME2(3)", "unit_id": "NVARCHAR(64)",
    "qc_target": "FLOAT", "qc_score": "FLOAT", "qc_deviation": "FLOAT",
    "qc_pass": "BIT", "defect_list": "NVARCHAR(1000)",
}


def _hook(target: dict):
    kind = target["kind"]
    if kind == "mysql":
        from airflow.providers.mysql.hooks.mysql import MySqlHook
        return MySqlHook(mysql_conn_id=target["conn"])
    if kind == "postgres":
        from airflow.providers.postgres.hooks.postgres import PostgresHook
        return PostgresHook(postgres_conn_id=target["conn"])
    if kind == "oracle":
        from airflow.providers.oracle.hooks.oracle import OracleHook
        return OracleHook(oracle_conn_id=target["conn"])
    from airflow.providers.microsoft.mssql.hooks.mssql import MsSqlHook
    return MsSqlHook(mssql_conn_id=target["conn"])


def _cast(col: str, val, time_cols: set):
    """CSV 문자열 → 드라이버가 받는 파이썬 타입.

    빈 문자열을 NULL 로 접는 게 핵심이다 — Postgres 는 '' → NULL 암묵 변환이 없어
    nullable 숫자 컬럼(set_delta)에 '' 가 가면 invalid input syntax 로 터진다.
    날짜를 문자열로 넘기지 않는 이유는 Oracle 이 TO_TIMESTAMP 없이 안 받기 때문이다.
    """
    v = (val or "").strip()
    if not v:
        return None
    if col in time_cols:
        return datetime.strptime(v, "%Y-%m-%d %H:%M:%S")
    if col in BOOL_COLS:
        return v.lower() in ("true", "t", "1", "y", "yes")
    if col in NUM_COLS:
        return float(v)
    return v


def _read_rows(path: str, target: dict, day: date):
    """CSV → (컬럼목록, 값 튜플 리스트). 시간 이동 + 키 접미까지 여기서 끝낸다."""
    shift = timedelta(days=(day - SRC_ANCHOR).days) if SHIFT_DATES else timedelta(0)
    suffix = f"-{day:%Y%m%d}" if SHIFT_DATES else ""
    time_cols, key_cols = set(target["time_cols"]), set(target["key_cols"])

    with open(path, encoding="utf-8") as fp:
        # csv 모듈이 따옴표로 묶인 콤마 필드("H2_VALVE,O2_VALVE")를 처리한다 — split(",") 금지
        reader = csv.DictReader(fp)
        cols = list(reader.fieldnames or [])
        rows = []
        for rec in reader:
            row = []
            for c in cols:
                v = _cast(c, rec[c], time_cols)
                if v is not None:
                    if c in time_cols:
                        v += shift
                    elif c in key_cols:
                        v += suffix
                row.append(v)
            rows.append(tuple(row))
    return cols, rows


def _upsert_sql(target: dict, cols: list) -> str:
    """방언별 upsert. 갈리는 지점은 바인드 스타일(Oracle 만 :n)과 구문 두 가지뿐이다.

    updated_at 을 명시적으로 갱신하는 게 의도적이다 — 값이 완전히 동일하면 MySQL/PG 가
    행을 건드리지 않아 binlog/WAL 레코드 자체가 안 생기고, CDC 스트림에 아무것도 안 뜬다.
    """
    kind, table, pk = target["kind"], target["table"], target["pk"]
    upd = [c for c in cols if c not in pk]   # MERGE 는 ON 절 컬럼을 UPDATE 할 수 없다
    names = ", ".join(cols)
    insert_from_src = ", ".join(f"S.{c}" for c in cols)

    if kind == "mysql":
        ph = ", ".join(["%s"] * len(cols))
        sets = ", ".join(f"{c}=VALUES({c})" for c in upd)
        return (f"INSERT INTO {table} ({names}) VALUES ({ph}) "
                f"ON DUPLICATE KEY UPDATE {sets}, updated_at=CURRENT_TIMESTAMP(3)")

    if kind == "postgres":
        ph = ", ".join(["%s"] * len(cols))
        sets = ", ".join(f"{c}=EXCLUDED.{c}" for c in upd)
        return (f"INSERT INTO {table} ({names}) VALUES ({ph}) "
                f"ON CONFLICT ({', '.join(pk)}) DO UPDATE SET {sets}, updated_at=now()")

    if kind == "oracle":
        src = ", ".join(f":{i} AS {c}" for i, c in enumerate(cols, 1))   # 바인드가 :n 이다
        on = " AND ".join(f"T.{c}=S.{c}" for c in pk)
        sets = ", ".join(f"T.{c}=S.{c}" for c in upd)
        return (f"MERGE INTO {table} T USING (SELECT {src} FROM dual) S ON ({on}) "
                f"WHEN MATCHED THEN UPDATE SET {sets}, T.updated_at=SYSTIMESTAMP "
                f"WHEN NOT MATCHED THEN INSERT ({names}) VALUES ({insert_from_src})")

    vals = ", ".join(f"CAST(%s AS {MSSQL_TYPES[c]})" for c in cols)
    on = " AND ".join(f"T.{c}=S.{c}" for c in pk)
    sets = ", ".join(f"T.{c}=S.{c}" for c in upd)
    return (f"MERGE {table} AS T USING (VALUES ({vals})) AS S ({names}) ON {on} "
            f"WHEN MATCHED THEN UPDATE SET {sets}, T.updated_at=SYSUTCDATETIME() "
            f"WHEN NOT MATCHED THEN INSERT ({names}) VALUES ({insert_from_src});")   # MERGE 는 ; 필수


def _oracle_sizes(cols: list, rows: list):
    """oracledb 는 executemany 의 첫 행만 보고 바인드 타입/크기를 정한다.

    첫 행이 NULL 이거나 짧으면 뒤 행에서 ORA-01461 / ORA-12899 로 터지므로
    전체 행을 훑어 최대 크기를 직접 준다.
    """
    import oracledb
    sizes = []
    for i in range(len(cols)):
        vals = [r[i] for r in rows if r[i] is not None]
        if not vals:
            sizes.append(1)
        elif isinstance(vals[0], datetime):
            sizes.append(oracledb.DB_TYPE_TIMESTAMP)
        elif isinstance(vals[0], (bool, int, float)):
            sizes.append(oracledb.DB_TYPE_NUMBER)
        else:
            sizes.append(max(len(str(v)) for v in vals))
    return sizes


def _load(target: dict, cols: list, rows: list):
    conn = _hook(target).get_conn()
    cur = conn.cursor()
    try:
        if target["kind"] == "oracle":
            cur.setinputsizes(*_oracle_sizes(cols, rows))
        cur.executemany(_upsert_sql(target, cols), rows)
        conn.commit()
    finally:
        cur.close()
        conn.close()


@dag(dag_id="cdc_seed_loader", schedule="0 1 * * *",
     start_date=pendulum.datetime(2026, 7, 30, tz="Asia/Seoul"),
     catchup=False, tags=["cdc", "qm"])
def cdc_seed_loader():

    DAY = '{{ data_interval_end.in_timezone("Asia/Seoul").strftime("%Y%m%d") }}'

    check = SSHOperator(
        task_id="check_snapshot",
        ssh_conn_id=SSH_CONN,
        command="D=" + DAY + "; "
                + " ".join(f'test -s {ROOT}/{t["ds"]}/$D/{t["f"]} &&' for t in TARGETS)
                + " echo OK",
    )

    @task
    def load_table(target: dict, **ctx):
        day = ctx["data_interval_end"].in_timezone("Asia/Seoul").date()
        remote = f'{ROOT}/{target["ds"]}/{day:%Y%m%d}/{target["f"]}'
        local = f'/tmp/{target["ds"]}_{day:%Y%m%d}.csv'

        SFTPHook(ssh_conn_id=SSH_CONN).retrieve_file(remote, local)
        try:
            cols, rows = _read_rows(local, target, day)
            if not rows:
                raise ValueError(f"빈 CSV: {remote}")
            _load(target, cols, rows)
        finally:
            if os.path.exists(local):
                os.remove(local)

        log.info("[적재] %s → %s(%s) %d행", target["ds"], target["table"], target["kind"], len(rows))
        return len(rows)

    check >> load_table.expand(target=TARGETS)


cdc_seed_loader()
