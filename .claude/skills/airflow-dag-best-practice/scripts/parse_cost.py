"""DAG 파일별 파싱 비용 측정 → dag-processor 가 30초마다 내는 비용을 본다.

스케줄러 파드 안에서 돌린다(같은 이미지 / 같은 마운트):
    kubectl exec -i -n data-layer deploy/airflow-scheduler -- python - < .claude/skills/airflow-dag-best-practice/scripts/parse_cost.py

- 매니저처럼 DAG 파일에 직접 적힌 airflow.* import 를 미리 불러 둔 뒤, 파일마다 새 프로세스에서 파싱한다
  → 그 파일이 '파싱마다 새로' 읽는 모듈과 시간만 남는다.
- 사본을 재려면 DAGS / ROOT 를 바꾼다. 하위 프로세스는 cwd="/" 로 띄운다
  → python 은 현재 폴더(파드 기본 /opt/airflow)를 import 경로 맨 앞에 넣어서, 안 그러면 사본 대신 원본을 읽는다.
"""
import collections
import glob
import os
import re
import subprocess
import sys

ROOT = os.environ.get("AIRFLOW_CODE_ROOT", "/opt/airflow")   # collector / utils / ... 가 있는 곳
DAGS = sorted(glob.glob(f"{ROOT}/dags/*.py"))
TOP = 6

CHILD = r'''
import importlib, sys, time
from airflow.models.dagbag import DagBag
from airflow.utils.file import iter_airflow_imports
import airflow.sdk
for f in %(dags)r:                       # 매니저가 미리 불러 두는 것 (DAG 파일에 적힌 airflow.*)
    for m in iter_airflow_imports(f):
        try:
            importlib.import_module(m)
        except Exception:
            pass
before = set(sys.modules)
sys.stderr.write("=== PARSE START ===\n"); sys.stderr.flush()
t = time.perf_counter()
bag = DagBag(dag_folder=%(dag)r, include_examples=False)
print("RESULT", round(time.perf_counter() - t, 3), len(set(sys.modules) - before), len(bag.import_errors))
'''

for dag in DAGS:
    r = subprocess.run([sys.executable, "-X", "importtime", "-c", CHILD % {"dags": DAGS, "dag": dag}],
                       capture_output=True, text=True, cwd="/", env=dict(os.environ, PYTHONPATH=ROOT))
    res = [l.split() for l in r.stdout.splitlines() if l.startswith("RESULT")]
    if not res:
        print(f"\n### {os.path.basename(dag)}: 실패\n{r.stderr[-500:]}")
        continue
    _, wall, mods, errs = res[0]
    rows = []
    for line in r.stderr.split("=== PARSE START ===", 1)[-1].splitlines():
        m = re.match(r"import time:\s+\d+ \|\s+(\d+) \|( *)(\S+)", line)
        if m:
            rows.append((len(m.group(2)), int(m.group(1)), m.group(3)))
    top = min((d for d, _, _ in rows), default=0)
    cost = collections.Counter()
    for depth, cum, name in rows:
        if depth == top:
            cost[name] += cum
    print(f"\n### {os.path.basename(dag)}: 파싱 {wall}초 / 새로 읽은 모듈 {mods}개 / import 에러 {errs}")
    for name, us in cost.most_common(TOP):
        print(f"   {us / 1000:7.1f} ms  {name}")
