# 🔄 데이터 처리 및 저장 아키텍처

> **Kafka 기반 데이터 수집/표준화/분배 파이프라인과 Kubernetes 기반 컴포넌트 배치 및 스토리지 복제 전략을 정의합니다.**

---
</br>

## 1️⃣ 데이터 흐름

```text
[데이터 수집]
1. Airflow Batch (배치)
2. TCP Socket (실시간)
3. Debezium CDC (실시간)
        │
        ▼
     raw.*    = 원본 데이터 적재 [Kafka]
        │
        ▼
    [Mapper]  = 품질 검증 + 데이터 표준화 [Kafka]
        │
        ▼
    <tenant>-cdm-topic = 표준화된 데이터 적재 [Kafka] (헤더 store_mask = 목적지 비트)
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
- **표준화** : `Mapper`가 `CDMEnvelope`로 변환 `Kafka` → 테넌트별 `<tenant>-cdm-topic` 토픽에 적재
- **확장** : **선언형 데이터 계약** = 새 토픽은 `config/topics/<토픽>.yaml` 추가로 처리 → 코드 수정 `X`
- **분배** : `Consumer`가 헤더 `store_mask` 비트로 자기 메시지만 골라 풀고(역직렬화 전 거르기), `targets`를 보고 자기 저장소에만 저장
- **품질** : `DQ` 실패 → `DLQ` / 설정 누락 → `Fail-Fast`
- **식별키** : **`tenant:domain:entity_type:id`**
- **신뢰성** : `at-least-once` + 멱등 `UPSERT/MERGE`
- **추적성** : `lineage-topic` → `Lineage Consumer` → `TimescaleDB` → 정합성 검증
  
---
</br>

## 2️⃣ 컴포넌트 배치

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