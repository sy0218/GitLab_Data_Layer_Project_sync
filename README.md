# 🏗️ 0. Data Layer 플랫폼 (통합 개요)

> `Kubernetes` 기반 인프라 위에서 **실시간/배치 데이터 파이프라인을 운영**하고,

> **다양한 데이터를 수집 / 표준화하여 에이전트가 활용할 수 있는 데이터 소스를 제공하는 플랫폼입니다.**

---
</br>

## 🤔 아키텍처 의사 결정 (ADR)

- **📨 브론즈 + 실버 레이어의 메시징 큐 아키텍처 결정 (`Kafka` vs `RabbitMQ`) → [`📘 정리 문서`](./docs/adr/kafka_vs_rabbitmq_adr.md)**
- **📦 데이터 저장소 계층 아키텍처 결정 (`HDFS + Object Storage` vs `Object Storage` 단일) → [`📘 정리 문서`](./docs/adr/storage_architecture_adr.md)**
- **🔄 `Airflow KubernetesExecutor` `DAG` 동기화 아키텍처 결정 (공유 스토리지 vs `inotify + rsync`) → [`📘 정리 문서`](./docs/adr/airflow_dag_sync_adr.md)**

---
</br>

## 1️⃣ 핵심 역할

> 목표 = 에이전트가 활용할 수 있는 **신뢰성 있는 데이터 소스 제공**

- 다양한 소스의 **정형/반정형 데이터 수집**
- 실시간/배치 방식을 통합하는 **데이터 파이프라인 운영**
- 데이터 정제 및 표준화를 통한 **공통 데이터 구조 구성**
- 목적에 맞는 데이터 저장소로 **변환/적재**

---
</br>

## 2️⃣ 데이터 처리 구조

**메달리온 아키텍처 = `Bronze` → `Silver` → `Gold`**

| Layer | 역할 |
|---|---|
| **Bronze** | 원천 데이터를 원본을 수집/보관 |
| **Silver** | 데이터 정제 + 검증 + 표준화 |
| **Gold** | 분석/서비스/에이전트가 바로 사용할 수 있도록 목적별 데이터 제공 |

---
</br>

## 3️⃣ 전체 흐름

```text
[Data Sources]
     │
     ▼
[수집]
실시간 / 배치
     │
     ▼
[Bronze]
Raw Data = 원천 데이터 보존
     │
     ▼
[Silver]
Cleansed Data = 정제 / 검증 / 표준화
     │
     ▼
[Gold]
Business Data = 데이터 마트 ↷
목적별 데이터 제공 (RDB, DataLake, Graph DB, Vector DB)
     │
     ▼
[Data Target]
Agent / Application
```

---
</br>

## 4️⃣ 프로젝트 구조

```
┌ CI/CD ───────── .gitlab-ci.yml + .gitlab/
│   MR 열림        [lint → 이미지 빌드(BuildKit) ──▶ Harbor 에 push]
│   develop merge  [Argo CD 배포 → 서버 코드 동기화 → 알림]
│
├ 애플리케이션 ── data_pipeline/
│   Python 워커 (수집 3경로 / 매퍼 / 컨슈머 / 계보 / 관리 API) + 워크로드 이미지 Dockerfile ──▶ Harbor
│
├ 클러스터 ────── Infrastructure-as-Code-Terraform.kubernetes/
│   300~400  Helm 차트     워크로드   Argo CD     [Kafka / HDFS / RustFS / Neo4j / Elasticsearch / PostgreSQL / 모니터링 / Airflow / Airflow 코드 동기화 / API / CDC / 파이프라인 / Spark]
│                                    helm 직접   [공용 base / 테스트 RDB]
│   100~200  Terraform     플랫폼                [Longhorn / MetalLB / ingress-nginx / CNPG / Argo CD / Harbor]
│
└ 노드 ────────── Infrastructure-as-Code-Ansible/
    OS 설정 → kubeadm + containerd + Cilium → Terraform / Helm / BuildKit 설치 → Longhorn 준비 | 로컬 PV 디렉토리 | /etc/hosts | DAG hostPath
    ap 192.168.56.38 (control-plane) / s1 192.168.56.39 / s2 192.168.56.40      Ubuntu 24.04
```

---
</br>

## 5️⃣ 저장소 3개 역할

| 저장소 | 도구 | 역할 | 완료 기준 |
|---|---|---|---|
| `Infrastructure-as-Code-Ansible` | `Ansible` | **노드/OS/K8s + 배포 전제조건 준비** | Node `Ready` |
| `Infrastructure-as-Code-Terraform.kubernetes` | `Terraform` → `100~200` | **플랫폼 배포** (Longhorn / MetalLB / ingress-nginx / CNPG / Argo CD / Harbor) | `terraform apply` 완료 |
| `Infrastructure-as-Code-Terraform.kubernetes` | `Helm` → `300` / `400` | **공용 base / 테스트 RDB 배포** | 파드 `Ready` |
| `Infrastructure-as-Code-Terraform.kubernetes` | `Helm` + `Argo CD` → `301~308` | **데이터 스토어 / 모니터링 / Airflow 배포 / API / CDC / 파이프라인 / Spark** (develop merge 후 GitLab CD 가 sync) | 앱 `Synced` / `Healthy` |
| `data_pipeline` | `Python` / `Dockerfile` | **애플리케이션 개발/이미지 빌드** | Harbor Push 완료 (`301~308` 이미지는 MR CI 가 push) |


---

### 의존 관계

```text
Ansible
  ↓
노드/OS/K8s + 배포 전제조건 준비
  ↓
Terraform
  ↓
플랫폼 구성 (Longhorn / MetalLB / ingress-nginx / CNPG / Argo CD / Harbor)
  ↓
data_pipeline
  ↓
이미지 빌드 → Harbor Push
  ↓
Helm + Argo CD
  ↓
Data Layer 워크로드 배포
```

- `Ansible` → `Terraform` → 이미지 Push → `Helm` / `Argo CD` 단방향 의존 → 앞 단계 결과물이 다음 단계의 전제조건
- 번호 = 적용 순서 (`300` Helm → `301~308` Argo CD → `400` Helm)
- `argocd/` 등록 차트는 MR CI 가 이미지 Push → develop merge 후 GitLab CD 가 sync
- 인프라/애플리케이션 설정은 values/ConfigMap → **설정 값/민감 값 중앙화**
  - 예외: `argocd/` 차트 이미지 태그는 → CD 가 Argo 파라미터로 주입
- 파이프라인 설정은 **RustFS `config` 버킷**에서 관리


---
</br>

## 6️⃣ 구축 순서 (End-to-End)

```text
1. Ansible → 노드 + OS + K8s + 배포 전제조건 준비 (Configuration)
   ↓
2. Terraform → 기본 인프라 + Argo CD + Harbor 구성 (Provisioning)
   ↓
3. Build & Push → 이미지 빌드 → Harbor Push
   ↓
4. Helm + Argo CD → Data Layer 전체 워크로드 배포
```

---

### 단계별 핵심
| 단계 | 담당 | 핵심 작업 |
|---|---|---|
| 1 | **Ansible** | 노드 설정 + K8s + 배포 도구(Terraform / Helm / BuildKit) + Local PV 디렉토리 등 사전 준비 |
| 2 | **Terraform** | `100~200` 플랫폼 인프라(Longhorn / MetalLB / ingress-nginx / CNPG) + Argo CD + Harbor 배포 |
| 3 | **Build Script** + **GitLab CI** | 이미지 빌드 → Harbor Push (`argocd/` 차트 이미지는 MR CI 가 Push) |
| 4 | **Helm** + **Argo CD** | `300` Helm → `301~308` Argo CD → `400` Helm 순서로 워크로드 배포 |

---

### 수동 작업
- `104-argocd` 배포 후 → CD 토큰 발급(GitLab 변수 `ARGOCD_AUTH_TOKEN`) / `argocd/` Application 등록
- `argocd/` 차트 첫 설치 → `argocd app set` / `sync` 손으로 1회 (이후 변경은 develop merge 시 GitLab CD)
- `301-rustfs` 배포 후 → `RustFS config` 버킷 `Seed`
- `306/400` 배포 후 → `Debezium Connector` / Airflow `cdc_*` Connection 등록

---

### 삭제
- 설치의 역순 → `400 → ... → 301` → `300` → `200 → 104 → 103 → 102 → 101 → 100`
  - Helm 차트 = `helm uninstall` / Argo 앱 = `argocd app delete` / 플랫폼 = `terraform destroy`
  - `300` 은 네임스페이스째 지우므로 반드시 `301~400` 먼저
- `[주의]` `kubectl delete application` 은 finalizer 가 없어 워크로드가 남는다
- `[주의]` 데이터 PVC 는 대부분 남는다 → 재설치 / 초기화 전 차트별 README '주의' 확인

> **핵심: `Ansible` → `Terraform` → `Image Push` → `Helm` + `Argo CD` 순서로 구축하고, 각 단계의 결과물이 다음 단계의 전제조건이 된다.**
>
> **구축 뒤 `argocd/` 차트 변경은 MR(빌드 → Push) → develop merge(GitLab CD 가 sync)로 배포한다.**


---
</br>

## 7️⃣ 데이터 흐름

```text
[데이터 수집]
1. Airflow Batch (배치)
2. TCP Socket (실시간)
3. Debezium CDC (실시간)
        │
        ▼
     raw.*    = 원본 데이터 적재 
        │
        ▼
    [Mapper]  = 품질 검증 + 데이터 표준화
        │
        ▼
    cdm-topic = 표준화된 데이터 적재
        │
        ▼
 [Consumer]   = 저장소 별 독립적으로(비동기) 데이터 소비
   ├─▶ PostgreSQL
   ├─▶ Neo4j
   └─▶ Iceberg(HDFS)
```

---

### 핵심

- **수집** : `Batch` / `Socket` / `CDC`로 이기종 데이터를 `Kafka` → `raw.*` 토픽에 적재
- **표준화** : `Mapper`가 `CDMEnvelope`로 변환 `Kafka` → `cdm-topic` 토픽에 적재
- **확장** : **선언형 데이터 계약** = 새 도메인은 `config/<domain>.yaml` 추가로 처리 → 코드 수정 `X`
- **분배** : `Consumer`가 `targets`를 보고 자기 저장소에만 저장
- **품질** : `DQ` 실패 → `DLQ` / 설정 누락 → `Fail-Fast`
- **식별키** : **`tenant:domain:entity_type:id`**
- **신뢰성** : `at-least-once` + 멱등 `UPSERT/MERGE`
- **추적성** : `lineage-topic` → `Lineage Consumer` → `TimescaleDB` → 정합성 검증
  
---
</br>

## 8️⃣ 컴포넌트 배치

### 핵심 구조

```text
[Ansible]
   ↓ 노드/디렉토리/네트워크 준비
        │
        ▼
[Kubernetes]
   ├─ Private Registry
   │   └─ Harbor
   │
   ├─ Data Store
   │   ├─ PostgreSQL
   │   ├─ Kafka
   │   ├─ Hadoop
   │   ├─ RustFS
   │   ├─ Elasticsearch
   │   └─ Neo4j
   │
   └─ Application
       ├─ Airflow
       ├─ Data Layer API
       ├─ Debezium CDC
       ├─ Mapper / Consumer
       └─ Spark
```

---

### 쿠버네티스 스토리지 기준

> **핵심 = 데이터 복제를 누가 책임지는가?**

- 애플리케이션 자체 복제 → `Local PV`
  - `Kafka` / `HDFS` / `Elasticsearch` → `hostNetwork`
  - `RustFS` → EC 2+1, 파드 네트워크
- 스토리지에서 복제 → `Longhorn`
  - `Neo4j`
- `DB` 자체 복제 → `CNPG`
  - `PostgreSQL`

---
</br>

## 9️⃣ 저장소 간 공통 설정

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

## 📌 공통 운영 규칙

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
</br>

## 📖 더 읽기

| 문서 | 내용 |
|---|---|
| `Infrastructure-as-Code-Ansible/README.md` | Ansible 롤/플레이북/인벤토리 |
| `Infrastructure-as-Code-Terraform.kubernetes/README.md` | 스택 배포/검증/스토리지/접속/삭제 |
| `data_pipeline/README.md` | Topic/Mapper/Consumer 계약 및 도메인 추가 |
| 각 저장소 `CLAUDE.md` | 작업 규칙 및 주요 설계 결정 |

> **핵심:** README는 **구축/운영 방법**, `CLAUDE.md`는 **작업/설계 규칙**을 확인한다.

---
</br></br>


# 🎯 1. 프로젝트 범위

* **Infrastructure**: IaC 기반 인프라 구성 및 운영 환경 구축
* **Kubernetes Platform**: 컨테이너 기반 애플리케이션 실행 및 데이터 처리 플랫폼 구축
* **GitLab CI/CD**: GitLab 기반 소스 관리 및 테스트·빌드·배포 자동화
* **Data Pipeline**: 다양한 데이터 수집 → 표준화 → 가공 → 적재
* **Data Storage**: 요구사항에 따른 데이터 저장소 구성
* **Application**: 데이터 조회 및 관리를 위한 Data Layer UI/API
* **Agent Data**: 에이전트가 활용할 수 있는 형태의 데이터 제공

```text
[Data Source]
      ↓
[Collect]
      ↓
[Standardize / Transform]
      ↓
[Data Layer]
      ↓
[Data Source / API / UI]
      ↓
[Agent → RDB / Data Lake / Vector DB / Graph DB]
```

---
</br></br>


# 🔀 2. 형상관리 전략

- **각 개발자는 개인 작업 브랜치를 생성하여 작업합니다.**
- **`Commit Convention` 파일을 확인한 후, 규칙에 맞게 커밋 메시지를 작성합니다.**
  - `COMMIT_CONVENTION.md` 파일 확인

---

## 1️⃣ 브랜치 전략 ( Branch Strategy )

- 개발자는 **개인 작업 브랜치**를 생성하여 작업합니다.

```text
develop
   │
   ├── feature_이름_년월일/작업내용
   ├── feature_이름_년월일/작업내용
   └── feature_이름_년월일/작업내용
```

---

## 2️⃣ 브랜치 네이밍 ( Branch Naming )

```text
feature_<작업자>_<YYYYMMDD>/<작업내용>
```

- 예시 ↷

```text
feature_seyong_20261008/kafka_pipeline
feature_seyong_20261008/postgres_schema
feature_seyong_20261008/data_api
```

---

## 3️⃣ 개발 흐름

```text
develop
   ↓
개인 Feature Branch 생성
   ↓
개발 / 테스트
   ↓
Commit & Push
   ↓
Merge Request
   ↓
develop Merge
```

* `develop` 직접 Push 지양
* 모든 기능 개발은 `Feature Branch` 에서 수행
* 작업 완료 후 `Merge Request` 를 통해 `develop`에 반영
* 작업 단위는 가능한 한 작게 유지

---