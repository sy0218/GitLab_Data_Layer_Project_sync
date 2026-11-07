# 🏗️ 0. Data Layer 플랫폼 (통합 개요)

> `Kubernetes` 기반 인프라 위에서 **실시간/배치 데이터 파이프라인을 운영**하고,

> **다양한 데이터를 수집 / 표준화하여 에이전트가 활용할 수 있는 데이터 소스를 제공하는 플랫폼입니다.**

---

## 🤔 아키텍처 의사 결정 (ADR)

- **📨 브론즈 + 실버 레이어의 메시징 큐 아키텍처 결정 (`Kafka` vs `RabbitMQ`) → [`📘 정리 문서`](./docs/adr/kafka_vs_rabbitmq_adr.md)**
- **📦 데이터 저장소 계층 아키텍처 결정 (`HDFS + Object Storage` vs `Object Storage` 단일) → [`📘 정리 문서`](./docs/adr/storage_architecture_adr.md)**
- **🔄 `Airflow KubernetesExecutor` `DAG` 동기화 아키텍처 결정 (공유 스토리지 vs `inotify + rsync`) → [`📘 정리 문서`](./docs/adr/airflow_dag_sync_adr.md)**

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
</br>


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
</br>

# 🔔 3. 모니터링 (관측성)

> **프로젝트 주요 컴포넌트의 상태, 리소스 사용량 및 장애 지표를 수집하고 모니터링합니다.**

- **🌐 베어메탈 로드밸런서 구성 및 VIP 광고 모니터링 (`MetalLB`) → [`📘 정리 문서`](./docs/monitoring/metallb.md)**

---