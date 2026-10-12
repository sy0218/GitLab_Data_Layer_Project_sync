# 🏗️ 0. Data Layer 플랫폼 (통합 개요)

> Kubernetes 기반 인프라 위에서 **실시간/배치 데이터 파이프라인을 운영**하고,

> **다양한 데이터를 수집 / 표준화하여 에이전트가 활용할 수 있는 데이터 소스를 제공하는 플랫폼입니다.**

---

### 핵심 역할

> 핵심/목표 = 에이전트가 활용할 수 있는 **신뢰성 있는 데이터 소스 제공**

- 다양한 소스의 **정형/반정형 데이터 수집**
- 실시간/배치 방식의 **데이터 파이프라인 운영**
- 데이터 정제 및 표준화를 통한 **공통 데이터 구조 구성**
- 목적에 맞는 데이터 저장소로 **변환/적재**

---

### 데이터 처리 구조

**메달리온 아키텍처 = Bronze → Silver → Gold**

| Layer | 역할 |
|---|---|
| **Bronze** | 원천 데이터를 원본에 가깝게 수집/보관 |
| **Silver** | 데이터 정제/검증/표준화 및 구조화 |
| **Gold** | 분석/서비스/에이전트가 바로 사용할 수 있도록 목적별 데이터 제공 |

---

### 전체 흐름

```text
[Data Sources]
     │
     ▼
[수집]
실시간 / 배치
     │
     ▼
[Bronze]
Raw Data
원천 데이터 보존
     │
     ▼
[Silver]
정제 / 검증 / 표준화
     │
     ▼
[Gold]
목적별 데이터 제공 (RDB, DataLake, Graph DB, Vector DB)
     │
     ▼
[Data Target]
Agent / Application
```

---
</br>

## 🧱 프로젝트 구조


```
┌ 애플리케이션 ── data_pipeline/
│   Python 워커(수집 3경로 / 매퍼 / 컨슈머 / 계보 / 관리 API) + Dockerfile ──▶ Harbor 에 push
│
├ 클러스터 ────── Infrastructure-as-Code-Terraform.kubernetes/
│   300~400  Helm 차트     워크로드   Kafka / HDFS / MinIO / Neo4j / Elasticsearch / PostgreSQL / 모니터링 / Airflow / API / CDC / 파이프라인 / Spark / 테스트 RDB
│   100~200  Terraform     플랫폼    Longhorn / MetalLB / ingress-nginx / CNPG / Argo CD / Harbor
│
└ 노드 ────────── Infrastructure-as-Code-Ansible/
    OS 설정 → kubeadm + containerd + Cilium → Terraform / Helm / BuildKit 설치 → 로컬 PV 디렉토리 | /etc/hosts | DAG hostPath
    ap 192.168.56.38 (control-plane) / s1 192.168.56.39 / s2 192.168.56.40      Ubuntu 24.04
```

---
</br>

## 📂 저장소 3개 역할

| 저장소 | 역할 | 완료 기준 |
|---|---|---|
| `Infrastructure-as-Code-Ansible` | **노드/OS/K8s 준비** | Node `Ready` |
| `Infrastructure-as-Code-Terraform.kubernetes` | **K8s 인프라/플랫폼 배포** | `data-layer` 배포 완료 |
| `data_pipeline` | **애플리케이션 개발/이미지 빌드** | Harbor Push 완료 |

---

### 의존 관계

```text
Ansible
  ↓
노드/K8s 준비
  ↓
Terraform + Helm
  ↓
Data Layer 플랫폼 구성
  ↓
data_pipeline
  ↓
애플리케이션 이미지 배포
```

- Ansible → Terraform/Helm → Application 단방향 의존
- 번호 = 적용 순서
- 인프라/애플리케이션 설정은 values/ConfigMap → **설정 값/민감 값 중앙화**
- 파이프라인 설정은 **MinIO config**에서 관리

---
</br>

## 🔁 구축 순서 (End-to-End)

```text
1. Ansible → 노드 + OS + K8s + 배포 전제조건 준비 (Configuration)
   ↓
2. Terraform → 기본 인프라 + Harbor 구성 (Provisioning)
   ↓
3. Build & Push → 애플리케이션 이미지 Push → Harbor
   ↓
4. Helm → Data Layer 전체 워크로드 배포
```

---

### 단계별 핵심
| 단계 | 담당               | 핵심 작업                                     |
| -- | ---------------- | ----------------------------------------- |
| 1  | **Ansible**      | 노드 설정 + K8s + Local PV 디렉토리 등 사전 준비       |
| 2  | **Terraform**    | 플랫폼 인프라 및 Harbor 배포                       |
| 3  | **Build Script** | 이미지 빌드 → Harbor Push                      |
| 4  | **Helm**         | `300 → 301 → 302 → ... → 400` 순서로 워크로드 배포 |

---

### 수동 작업
- `301-minio` 배포 후 → `MinIO config` 버킷 `Seed`
- `306/400` 배포 후 → `Debezium Connector` / `Airflow Connection` 등록

---

### 삭제
- `Helm` 400 → ... → 300

> **핵심: `Ansible` → `Terraform` → `Image Push` → `Helm` 순서로 구축하고, 각 단계의 결과물이 다음 단계의 전제조건이 된다.** 


---
</br>

## 🧭 데이터 흐름

```text
[데이터 수집]
1. Airflow Batch (배치)
2. TCP Socket (실시간)
3. Debezium CDC (실시간)
        │
        ▼
     raw.*
        │
        ▼
    [Mapper]
        │
        ▼
    cdm-topic
        │
        ▼
 [Consumer × 3]
   ├─▶ PostgreSQL
   ├─▶ Neo4j
   └─▶ Iceberg(HDFS)
```

---

### 핵심

- **수집** : `Batch` / `Socket` / `CDC`로 이기종 데이터를 `Kafka` → `raw.*` 토픽에 적재
- **표준화** : `Mapper`가 `CDMEnvelope`로 변환 `Kafka` → `cdm-topic` 토픽에 적재
- **분배** : `Consumer`가 `targets`를 보고 자기 저장소에만 저장
- **식별키** : **`tenant:domain:entity_type:id`**
- **확장** : 새 도메인은 `config/<domain>.yaml` 추가로 처리 → 코드 수정 `X`
- **품질** : `DQ` 실패 → `DLQ` / 설정 누락 → `Fail-Fast`
- **신뢰성** : `at-least-once` + 멱등 `UPSERT/MERGE`
- **추적성** : `lineage-topic` → `Lineage Consumer` → `TimescaleDB` → 정합성 검증
  
---

## 🤔 아키텍처 의사 결정 (ADR)

### 📨 브로즈 / 실버 레이어 → 핵심 역할
- Raw 저장 (브론즈)       = 원천 데이터 저장
- 데이터 품질 검증 (DQ)   = "선언형 데이터 계약" 으로 데이터 품질 검증
- 데이터 표준화 (CDM)     = "선언형 데이터 계약" 으로 데이터 표준화
- 표준화 데이터 저장 (실버)
   - **표준화된 데이터는 cdm-topic 에 모이고 → 목적 저장소(골드) 별 컨슈머가 소비합니다.**
- 실패 데이터 보존 (DLQ)  = 데이터 품질 검증 / 데이터 표준화 / 목적 저장소 별 컨슈머 → 실패 시, 각 카테고리별 데이터를 보존합니다.
   - **실패 데이터는 원인 분석 → 재처리를 위해 보존합니다.**

> **따라서, 브론즈 / 실버 레이어는 → 데이터를 안정적으로 보존하는 버퍼 역할과 + 처리량이 중요한 단계입니다.**

---

### 📨 브로즈 / 실버 레이어 → 핵심 요구사항

> **데이터를 안정적으로 보존하고 + 처리하기 위한 요구사항을 List Up 해보자.**

- **요구사항 1) 고가용성 + 내결함성 지원**
   - 장애가 발생해도 서비스가 중단되지 않고 안정적으로 메시지를 처리할 수 있어야 한다.
- **요구사항 2) 수평 확장 지원**
   - 데이터 유입량을 언제든지 늘어날 수 있다. ↷
      - 아키텍처가 변하지 않고 + 수평 확장으로 대응이 가능해야 합니다. 
- **요구사항 3) 다중 소비자 지원**
   - 표준화된 데이터를 여러 시스템에서 독립적으로 소비할 수 있어야 한다.
- **요구사항 4) 데이터 재처리 지원**
   - 처리 완료된 데이터라도 애플리케이션 요구사항에 맞춰 다시 처리할 수 있어야 한다.
- **요구사항 5) 높은 처리량**
   - 원시 데이터가 → 표준화 되고 → 요구사항에 맞는 마트에 적재까지 파이프라인으로 각 단계 지연없이 안정적으로 처리할 수 있어야 한다.

---

### 📨 브로즈 / 실버 레이어 → 아키텍처 의사결정 (ADR)
- **메시지를 보존하고 → 비동기적으로 안정적으로 처리하기 위한 큐를 고민했습니다.**

---

#### 후보 비교
- 메시지 큐로 널리 사용되는 **Apache Kafka**와 **RabbitMQ**를 비교하여, 우리 요구사항에 가장 적합한 프레임워크를 선정한다.

---

#### 테스트 시나리오
1KB 메시지를 기준으로 테스트하며, Producer 1개 환경에서 각 기능별 특성에 맞게 검증한다.

시나리오	목적	테스트 방식
S1. 단일 처리량/지연	기본 성능 비교	동일 조건으로 메시지 발행·소비 처리량과 지연시간 측정
S2. Fan-out	여러 소비자가 같은 데이터를 처리하는 구조 검증	Kafka는 Consumer Group 방식, RabbitMQ는 Queue 복제 방식으로 비교
S3. Replay	소비 완료 후 재처리 가능 여부 검증	Kafka는 Offset 이동으로 재소비, RabbitMQ는 재발행 방식으로 검증

---

#### 테스트 실측 결과

항목	Kafka 4.3.1	RabbitMQ 4.3.4	결과
Producer 처리량	313,676 msg/s	112,866 msg/s	Kafka 약 +178% 빠름
Consumer 처리량	192,057 msg/s	94,428 msg/s	Kafka 약 +103% 빠름
팬아웃(3개 소비처)	데이터 1벌 저장 후 3개 그룹 전달	3개 Queue에 각각 저장	Kafka 저장 효율 우위
Replay(재소비)	Offset 이동으로 100% 재처리 가능	ACK 후 삭제되어 재처리 불가	Kafka 구조적 우위
메모리 사용량	약 1.1GB	약 397MB	RabbitMQ 약 64% 적음
CPU 사용량 (32 core 중)	유휴 1.8% / 부하 시 최대 약 2.1 core	유휴 0.1% / 부하 시 최대 약 3.6 core	Kafka가 더 적은 CPU로 더 많이 처리
CPU 효율 (core당 처리량)	약 149,000 msg/s per core	약 31,000 msg/s per core	Kafka 약 5배 효율

---

#### 최종 아키텍처 의사결정

최종 평가 항목
항목	Kafka	RabbitMQ
주요 목적	대용량 이벤트 스트리밍	안정적인 메시지 전달 Queue
처리량	313,676 msg/s	112,866 msg/s (Kafka 약 2.8배)
메시지 보존	로그 기반 저장 (기간 설정 가능)	ACK 후 기본 삭제
재처리(Replay)	Offset 이동으로 재소비 가능	기본 미지원 (재발행 필요)
Publish / Subscribe	Consumer Group 기반 다중 소비	Exchange + Queue 기반 지원
Fan-out	저장 데이터 1벌 → 여러 Consumer Group 전달	Queue별 메시지 복제 필요
대규모 데이터 파이프라인	적합 (CDC, ETL, Data Platform)	제한적
실시간 처리	높은 처리량 기반 이벤트 처리	낮은 지연 메시지 전달
운영 난이도	높음 (Partition, Broker, Offset 관리)	낮음 (Queue 중심 관리)
메모리 사용량	부하 시 약 1.1GB	부하 시 약 397MB (Kafka 대비 약 64% 적음)
CPU 사용량	부하 시 최대 약 2.1 core (32 core 중)	부하 시 최대 약 3.6 core (Kafka 대비 약 1.7배 많음)
CPU 효율	약 149,000 msg/s per core	약 31,000 msg/s per core

RabbitMQ는 재처리의 한계뿐만 아니라 처리량도 kafka에 비해 떨어짐..
메시지 한건마다 처리를 보장하는 기능에 는 좋지만 다양한 메시지를 지속적으로 보존하고 처리하는 애플리케이션 워크로드에서는 Kafka가 적합합니다.

Kafka는
높은 처리량으로 대량 이벤트 처리 가능
메시지를 로그 형태로 보존하여 Replay 가능
하나의 데이터를 여러 Consumer Group이 재사용 가능
따라서 Data Layer의 이벤트 수집/변환/전달 구조에 Kafka가 더 적합하다고 판단하였다.

----

#### Kafka의 단점 및 보완 (Kafka 선택으로 포기하는 점)


포기하는 점	대응 방안
Kafka 운영 복잡도 증가 (Broker, Partition, Consumer Offset 관리 필요)	Kafka UI(provectuslabs/kafka-ui)를 활용해 토픽/Partition/Consumer 상태를 쉽게 관리하고, Kafka Exporter + Prometheus + Grafana 기반으로 카프카 브로커 운영 상태를 모니터링
높은 메모리 사용량 (JVM 메모리, Broker 부하 증가)	JMX 기반으로 Kafka Broker 리소스를 모니터링하고, Prometheus + Grafana 알람을 통해 CPU/Memory/Throughput 이상 상태를 감지. JVM 힙은 기본 1GB로 시작해 워크로드에 맞게 조정. Consumer/Producer는 Kubernetes 기반 동적 스케일링으로 처리량 변화에 대응


---

### 🐘 Hadoop

#### 🤔 Hadoop ADR (아키텍처 의사결정)



---
</br>

## 🗺️ 컴포넌트 배치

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
   │   ├─ MinIO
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

- 애플리케이션 자체 복제 → `hostNetwork` + `Local PV`
  - `Kafka` / `HDFS` / `Elasticsearch`
- 스토리지에서 복제 → `Longhorn`
  - `MinIO` / `Neo4j`
- `DB` 자체 복제 → `CNPG`
  - `PostgreSQL`

---
</br>

## 🔗 저장소 간 공통 설정

세 저장소가 **같은 값을 참조하는 항목은 반드시 동기화**해야 합니다.

| 공통 설정 | 관리 포인트 |
|---|---|
| **노드 정보** | `ap / s1 / s2` + IP |
| **Ingress VIP** | `192.168.56.240` |
| **Harbor 주소** | `data-layer-harbor:80` |
| **이미지 Tag** | `global.imageTag` = `build_and_push.sh <TAG>` |
| **Local PV 경로** | Ansible 디렉토리 ↔ Helm 경로 일치 |
| **DAG 경로** | `/project/data_pipeline/data_layer_airflow` |
| **Kafka Topic / Mapper** | Topic 16개 + Mapper 8개 |
| **Iceberg Catalog** | `cdm` |
| **도메인 / DQ 설정** | MinIO `config` = 런타임 원천 |

### 핵심

```text
Ansible
  ↕
Terraform / Helm
  ↕
data_pipeline
```

- 같은 인프라 값은 3개 저장소에서 동일하게 유지
- 특히 `Node` / `VIP` / `Harbor` / `Tag` / `Path` / `Kafka` 계약은 불일치하면 배포/실행 오류 발생
- 도메인 설정과 `DQ Schema`는 `MinIO`가 운영 원천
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
  - 중요한 설정에 기본값을 두지 않음
  - Ansible `assert` / Terraform 변수 / Helm Schema로 사전 검증
  - **잘못된 설정으로 실행하는 것보다 즉시 실패하는 것을 우선**

- **변경은 사람이 실행**
  - `apply / destroy / install / upgrade / uninstall` → 엔지니어 직접 실행
  - 자동화는 `plan / validate / lint / template / dry-run`까지

- **Kubernetes 직접 수정 금지**
  - `kubectl edit/apply`로 `data-layer` 리소스 직접 변경하지 않음
  - **values 수정 → `helm upgrade`**로 변경

- **이미지는 Harbor만 사용**
  - 외부 이미지를 직접 Pull하지 않고 **Harbor에 재호스팅**
  - `IfNotPresent` 사용 → **이미지 Tag 재사용 금지**

- **문서/커밋 규칙**
  - 각 저장소의 `COMMIT_CONVENTION.md` 준수
    - 코드 주석/문서는 **한국어로 작성하고 "왜"를 설명**
    - 커밋 형식: `type(scope): subject`

> **핵심 : `버전 고정 + 사전 검증 + 사람 승인 배포 + 선언적 변경 + Harbor 단일 경로`를 원칙으로 운영한다.**

---
</br>

## 🧪 기본 검증


```bash
# Python Unit Test → 56개
cd /project
python3 -m unittest discover -s data_pipeline/tests -v

# Python 코드 검사
cd /project/data_pipeline
ruff check .

# Ansible 문법 검사
cd /project/Infrastructure-as-Code-Ansible
ansible-playbook --syntax-check k8s_ansible.yml

# Terraform / Helm 검증
cd /project/Infrastructure-as-Code-Terraform.kubernetes
terraform -chdir=100-base validate
helm lint 301-kafka -f values.common.yaml
```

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
</br>

## 🎯 1. 프로젝트 범위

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

## 🔀 2. 형상관리 전략

- **각 개발자는 개인 작업 브랜치를 생성하여 작업합니다.**
- **`Commit Convention` 파일을 확인한 후, 규칙에 맞게 커밋 메시지를 작성합니다.**
  - `COMMIT_CONVENTION.md` 파일 확인

---

### 2-1. Branch Strategy

개발자는 **개인 작업 브랜치**를 생성하여 작업합니다.

```text
develop
   │
   ├── feature_이름_년월일/작업내용
   ├── feature_이름_년월일/작업내용
   └── feature_이름_년월일/작업내용
```

---

### 2-2. Branch Naming

```text
feature_<작업자>_<YYYYMMDD>/<작업내용>
```

예시 ↷

```text
feature_seyong_20261008/kafka_pipeline
feature_seyong_20261008/postgres_schema
feature_seyong_20261008/data_api
```

---

### 2-3. 개발 흐름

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
* 모든 기능 개발은 Feature Branch에서 수행
* 작업 완료 후 Merge Request를 통해 `develop`에 반영
* 작업 단위는 가능한 한 작게 유지

---
