# ⚙️ 설정 및 운영

> **`Ansible` / `Terraform` / `Helm` / `Application` 간 `Configuration Contract` 를 일관되게 유지하고, 버전 고정/사전 검증/중앙 설정 관리를 통해 배포 안정성을 확보합니다.**

---
</br>

## 1️⃣ 저장소 간 공통 설정

세 저장소가 **같은 값을 참조하는 항목은 반드시 동기화**해야 합니다.

| 공통 설정 | 값 | 맞춰야 하는 곳 |
|---|---|---|
| **노드 정보** | `ap / s1 / s2` + IP | Ansible `host.yml` ↔ `global.nodes` / `global.kafka.brokers` |
| **VIP** | `192.168.0.240` (Ingress) / `192.168.0.241` (PostgreSQL) | Ansible `ingress_vip` ↔ `102-ingress` ↔ `global.ingressVip` / `102-ingress` ↔ `303-postgres` `externalIp` |
| **Ingress 호스트 이름** | `data-layer-*` | Ansible `/etc/hosts` ↔ `global.hosts` / `200-harbor` / `104-argocd` |
| **Harbor 주소** | `data-layer-harbor:80` | Ansible(containerd / BuildKit) ↔ `200-harbor` ↔ `global.harborRegistry` ↔ CI `HARBOR_URL` |
| **이미지 Tag** | Helm 차트 = `global.imageTag` / `argocd/` 차트 = 소스 해시 | `build_and_push.sh <TAG>` ↔ `global.imageTag` / 해시는 Git 에 없음 → CI 빌드 ↔ CD 주입 |
| **Local PV 경로** | `/data/<서비스>` | Ansible `group_vars` ↔ `global.kafka` / `301-*` values / Longhorn = `100-base` |
| **DAG 경로** | `/data_layer_project/data_pipeline/data_layer_airflow` | Ansible `airflow_repo_dir` ↔ `304-airflow` / `304-airflow-rsync` / `308-spark` |
| **Kafka Topic / Mapper** | Topic 16개 + Mapper 8개 | `301-kafka` `topics` ↔ `307-pipeline` `mapper.modules` ↔ `global.env` 토픽 이름 |
| **Iceberg Catalog** | `cdm` | `cdm_consumer_warehouse` ↔ `308-spark` |
| **도메인 / DQ 설정** | RustFS `config` = 런타임 원천 | `global.objstore` (endpoint / 버킷) |

---

### 공통 값 지정 위치 (설정 / 민감 값 중앙화)

```text
values.common.yaml (global)               ← 공통 값은 여기 한 곳에만 지정
  ├─▶ 모든 차트가 렌더에 사용 (helm -f / Argo valueFiles)
  └─▶ 300-data-layer-base
        ├─ ConfigMap data-layer-env       ← global.env + 조립한 접속 주소
        └─ Secret    data-layer-secrets   ← global.secrets
              ↓ envFrom / valueFrom
        301~400 워크로드 → data_pipeline 코드가 환경변수로 읽음
```

- 공통 값은 **`values.common.yaml` 의 `global` 한 곳에 지정** → 각 차트 `values.yaml` 에는 `global` 을 두지 않는다
- `300-data-layer-base` 가 ConfigMap / Secret 으로 만들어 워크로드에 주입 → **설정 값/민감 값 중앙화**
- 접속 주소(`KAFKA_BOOTSTRAP` / DSN / `*_URL`)는 값으로 적지 않는다 → `_helpers.tpl` 이 `global` 원본에서 조립
- 공통 값 변경 → `helm upgrade data-layer-base` 후 읽는 워크로드 재기동 (다른 릴리스라 자동 롤아웃 없음)
- Ansible `group_vars` / Terraform `tfvars` 는 `values.common.yaml` 을 읽지 않는다 → 노드 / VIP / 호스트 / Harbor / 경로는 손으로 맞춘다

---

### 핵심

```text
Ansible (host.yml / group_vars)
  ↕  노드 / VIP / 호스트 이름 / Harbor / Local PV / DAG 경로
Terraform (tfvars) / Helm + Argo CD (values.common.yaml → 300-data-layer-base)
  ↕  환경변수 / Topic / Iceberg Catalog / RustFS config
data_pipeline
```

- 같은 인프라 값은 3개 저장소에서 동일하게 유지
- 특히 `Node` / `VIP` / `Host` / `Harbor` / `Tag` / `Path` / `Kafka` 계약은 불일치하면 배포/실행 오류 발생
- 도메인 설정과 `DQ Schema`는 `RustFS`가 운영 원천
- `Git`의 `config/`, `schemas/`는 초기 `Seed`
- 즉, 코드보다 저장소 간 `Configuration Contract`를 맞추는 것이 핵심


---
</br>

## 2️⃣ 공통 운영 규칙

- **버전 고정**
  - 모든 인프라 도구는 정확한 버전 사용
  - `latest`, 버전 범위 지정 금지
  - 업그레이드는 **버전 변경 커밋으로 관리**

- **Fail-Fast**
  - Ansible `assert` / Terraform 변수 / Helm Schema로 사전 검증
  - **잘못된 설정으로 실행하는 것보다 즉시 실패하는 것을 우선**

- **이미지는 Harbor만 사용**
  - 외부 이미지를 직접 Pull하지 않고 **Harbor에 재호스팅**
  - `IfNotPresent` 사용 → **이미지 Tag 재사용 금지**

- **문서/커밋 규칙**
  - 각 저장소의 `COMMIT_CONVENTION.md` 준수
    - 코드 주석/문서는 **한국어로 작성하고 "왜"를 설명**
    - 커밋 형식: `type(scope): subject`

> **핵심 : `버전 고정 + 사전 검증 + Harbor 단일 경로`를 원칙으로 운영한다.**

---