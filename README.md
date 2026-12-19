# 🏗️ 0. Data Layer 플랫폼 (통합 개요)

> `Kubernetes` 기반 인프라 위에서 **실시간/배치 데이터 파이프라인을 운영**하고,

> **다양한 데이터를 수집 / 표준화하여 에이전트가 활용할 수 있는 데이터 소스를 제공하는 플랫폼입니다.**

---

## 🤔 아키텍처 의사 결정 (ADR)

- **📨 브론즈 + 실버 레이어의 메시징 큐 아키텍처 결정 (`Kafka` vs `RabbitMQ`) → [`📘 정리 문서`](./docs/adr/kafka_vs_rabbitmq_adr.md)**
- **📦 데이터 저장소 계층 아키텍처 결정 (`HDFS + Object Storage` vs `Object Storage` 단일) → [`📘 정리 문서`](./docs/adr/storage_architecture_adr.md)**
- **🔄 `Airflow KubernetesExecutor` `DAG` 동기화 아키텍처 결정 (공유 스토리지 vs `inotify + rsync`) → [`📘 정리 문서`](./docs/adr/airflow_dag_sync_adr.md)**

---

## 🧐 더 나은 데이터 플랫폼을 위한 고민

### 🤖 `CI/CD` `Pipeline` 장애 원인 `AI` 분석
> **배포 및 파이프라인 실행 로그 기반 `CI/CD` 장애 원인 자동 분석 → [`📘 정리 문서`](https://markdownlivepreview.com/docs/insights/ai_root_cause_analysis.md)**

---

### 📜 `Contract` 기반 데이터 파이프라인 설계
> **`Data` `Contract` 기반 데이터 파이프라인 표준화 및 파이프라인 품질 관리 → [`📘 정리 문서`](https://markdownlivepreview.com/docs/insights/contract_based_pipeline.md)**

---

### ⚡ `Kafka` `Consumer` 성능 최적화
> **`Bitmask` 기반 `Header` 사전 필터링 및 테넌트별 `Topic` 분리로 역직렬화 / 네트워크 비용 최적화 → [`📘 정리 문서`](https://markdownlivepreview.com/docs/insights/kafka_optimization.md)**

---

### 🧠 `Data` `Hub` 기반 개발 가이드 `AI` `Agent`
> **`Data` `Contract` 및 `Data` `Hub` 메타데이터를 활용한 개발 가이드 자동화 → [`📘 정리 문서`](https://markdownlivepreview.com/docs/insights/data_guide_agent.md)**

---

### 🚨 `Airflow DAG` 기반 장애 보고 인터페이스 표준화
> **엔진 / `DAG` / 배치 등 장애 발생 지점에 관계없이 일관된 장애 정보 전달 및 `Airflow` 기반 이력 관리 / 알림 통합 → [`📘 정리 문서`](https://markdownlivepreview.com/docs/insights/airflow_failure_report.md)**
---

### 🌀 Airflow 태스크 모니터링 및 DAG 개발 자동화
> **`OTLP` `Push` 기반 태스크 리소스 수집 및 `DAG` 파싱 최적화 / `Claude` `Skill` 기반 `DAG` 작성 규칙 및 모니터링 자동화 → [`📘 정리 문서`](https://markdownlivepreview.com/docs/insights/airflow_task_resource_push.md)**

---

## 1️⃣ 데이터 레이어 플랫폼

- 프로젝트 목표
- 핵심 역할
- 메달리온 아키텍처
- 전체 데이터 흐름

→ **[`📘 정리 문서`](./docs/common/data_layer_architecture.md)**

---

## 2️⃣ 프로젝트 구조 및 구축 + 배포 가이드

- 프로젝트 저장소 구성
- `Ansible` / `Terraform` / `Helm` / `Argo CD` 역할
- `CI/CD` 흐름
- `End-to-End` 구축 순서

→ **[`📘 정리 문서`](./docs/common/deployment_architecture.md)**

---

## 3️⃣ 데이터 처리 및 저장 아키텍처

- 데이터 수집 및 처리 흐름
- `Bronze` / `Silver` / `Gold`
- `Mapper` / `Consumer`
- `CDM` 계약 및 데이터 식별키

→ **[`📘 정리 문서`](./docs/common/data_pipeline_architecture.md)**

---

## 4️⃣ 설정 및 운영

- 저장소 간 공통 설정
- `ConfigMap` / `Secret` 관리
- 공통 운영 규칙
- 버전 및 이미지 관리

→ **[`📘 정리 문서`](./docs/common/configuration_management.md)**

---

## 📖 더 읽기

| 문서 | 내용 |
|---|---|
| `Infrastructure-as-Code-Ansible/README.md` | Ansible 롤/플레이북/인벤토리 |
| `Infrastructure-as-Code-Terraform.kubernetes/README.md` | 스택 배포/검증/스토리지/접속/삭제 |
| `data_pipeline/README.md` | Topic/Mapper/Consumer 계약 및 도메인 추가 |
| 각 저장소 `CLAUDE.md` | 작업 규칙 및 주요 설계 결정 |

> **핵심:** README는 **구축/운영 방법**, `CLAUDE.md`는 **작업/설계 규칙**을 확인한다.

---
</br>


# 🎯 1. 프로젝트 범위

* **Infrastructure**: IaC 기반 인프라 구성 및 운영 환경 구축
* **Kubernetes Platform**: 컨테이너 기반 애플리케이션 실행 및 데이터 처리 플랫폼 구축
* **GitLab CI/CD**: GitLab 기반 소스 관리 및 테스트 / 빌드 / 배포 자동화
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
</br>


# 🔀 2. 형상관리 전략

- **각 개발자는 개인 작업 브랜치를 생성하여 작업합니다. → [`📘 상세 보기`](./docs/git_contrubution/git_branch_strategy.md)**
- **`Commit Convention` 파일을 확인한 후, 규칙에 맞게 커밋 메시지를 작성합니다.**
  - `COMMIT_CONVENTION.md` 파일 확인


---
</br>

# 🔔 3. 모니터링 (관측성)

> **프로젝트 주요 컴포넌트의 상태, 리소스 사용량 및 장애 지표를 수집/시각화하여 시스템의 상태를 파악하고 ↷
> 장애 발생 및 복구 상황을 알림으로 전달합니다.**

---

## 1️⃣ 모니터링 구성

- **`Prometheus`** → 컴포넌트 메트릭 수집 및 저장
- **`Grafana`** → 수집된 메트릭 시각화 및 대시보드 구성
- **`Grafana Alerting`** → 장애 조건 감지 및 알림 관리
- **`Discord Webhook`** → 장애 발생 및 복구 알림 전달

---

## 2️⃣ Discord 알림 및 검증

> **`Grafana Alerting`과 `Discord Webhook`을 연동하여 장애 발생(`FIRING`) 및 복구(`RESOLVED`) 상태를 전달합니다.**


### 🚨 알림 구성

```text
Kubernetes Secret
└── DISCORD_WEBHOOK_URL
        │
        │ envFrom
        ▼
     Grafana
     └── Alerting
         └── 연락처 (Contact Point)
             └── Webhook + Discord JSON 페이로드
                     │
                     ▼
                  Discord
                  ├── 장애 발생 (FIRING)
                  └── 장애 복구 (RESOLVED)
```

---

## 3️⃣ 컴포넌트별 모니터링 및 관측성

| 모니터링 항목 | 정리 문서 | Grafana 대시보드 |
|---|---|---|
| 🌐 **베어메탈 로드밸런서 구성 및 VIP 광고 모니터링 (`MetalLB`)** | [📘 정리 문서](./docs/monitoring/metallb.md) | [📊 Grafana 대시보드](http://data-layer-grafana/d/data-layer-metallb) |
| 🐘 **PostgreSQL 고가용성(HA) 클러스터 및 앱 접속 경로 모니터링 (`CNPG`)** | [📘 정리 문서](./docs/monitoring/postgres.md) | [📊 Grafana 대시보드](http://data-layer-grafana/d/data-layer-postgres) |
| 📨 **Kafka 브로커 / 컨트롤러 쿼럼 및 데이터 흐름(lag / DLQ) 모니터링 (`KRaft`)** | [📘 정리 문서](./docs/monitoring/kafka.md) | [📊 Grafana 대시보드](http://data-layer-grafana/d/data-layer-kafka) |
| 🌀 **Airflow 스케줄러 / DAG 실행 / 태스크 리소스 및 코드 동기화(rsync) 모니터링 (`StatsD` / `OTLP`)** | [📘 정리 문서](./docs/monitoring/airflow.md) | [📊 Grafana 대시보드](http://data-layer-grafana/d/data-layer-airflow) |

---