import pendulum
from airflow.sdk import dag
from airflow.providers.ssh.operators.ssh import SSHOperator

# 날짜 계산은 Airflow(pendulum) 템플릿에서 끝내고 원격엔 완성된 문자열만 주입
# → macOS BSD date/GNU 호환성 신경 X. data_root/retention 은 Variable 에서.
ROTATE_CMD = r"""
set -euo pipefail

ROOT="{{ var.json.collector_snapshot_config.data_root }}"
TODAY="{{ data_interval_end.in_timezone('Asia/Seoul').strftime('%Y%m%d') }}"
TOMORROW="{{ data_interval_end.in_timezone('Asia/Seoul').add(days=1).strftime('%Y%m%d') }}"
EXPIRED="{{ data_interval_end.in_timezone('Asia/Seoul').subtract(days=var.json.collector_snapshot_config.retention_days | int).strftime('%Y%m%d') }}"

echo "[snapshot] ROOT=$ROOT TODAY=$TODAY TOMORROW=$TOMORROW EXPIRED=$EXPIRED"

for ds in "$ROOT"/*/; do
  name=$(basename "$ds")

  # 1) 보존기간 지난 디렉토리 삭제
  if [ -d "${ds}${EXPIRED}" ]; then
    rm -rf "${ds}${EXPIRED}"
    echo "[snapshot] $name: removed expired ${EXPIRED}"
  fi

  # 2) 오늘 → 내일 (내일 있으면 삭제 후 재적재)
  if [ -d "${ds}${TODAY}" ]; then
    rm -rf "${ds}${TOMORROW}"
    cp -r "${ds}${TODAY}" "${ds}${TOMORROW}"
    echo "[snapshot] $name: copied ${TODAY} -> ${TOMORROW}"
  else
    echo "[snapshot] $name: TODAY ${TODAY} 없음 — 복사 건너뜀"
  fi
done

echo "[snapshot] done"
"""


@dag(
    dag_id="rotator_test_data",
    schedule="0 22 * * *", # 매일 22:00 KST
    start_date=pendulum.datetime(2026, 6, 25, tz="Asia/Seoul"),
    catchup=False,
    tags=["qm", "snapshot"],
)
def qm_snapshot_rotator():
    SSHOperator(
        task_id="rotate_snapshots",
        ssh_conn_id="data_node_ssh", # scripts/register_airflow_connections.sh 가 등록하는 SSH 커넥션
        command=ROTATE_CMD,
        cmd_timeout=900, # cp -r 길어질 수 있어 넉넉히
    )

qm_snapshot_rotator()
