# Data Layer

> **에이전트가 활용할 수 있는 데이터를 수집 / 표준화 / 제공하는 데이터 플랫폼**

다양한 형태의 데이터를 다양한 방식으로 수집하고,
데이터를 표준화 / 전처리하여 **요구사항에 맞는 Data Source로 제공**하는 것을 목표로 합니다.

---
</br>

## 1. 프로젝트 범위

* **Infrastructure**: IaC 기반 인프라 구성 및 운영 환경 구축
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

## 2. 형상관리 전략

- **각 개발자는 개인 작업 브랜치를 생성하여 작업합니다.**
- **`Commit Convention` 파일을 확인한 후, 규칙에 맞게 커밋 메시지를 작성합니다.**
  - `COMMIT_CONVENTION.md` 파일 확인

---

### 2-1. Branch Strategy

개발자는 **개인 작업 브랜치**를 생성하여 작업합니다.

```text
develop
   │
   ├── feature_이름_작업내용
   ├── feature_이름_작업내용
   └── feature_이름_작업내용
```

---

### 2-2. Branch Naming

```text
feature_<작업자>_<작업내용>
```

예시:

```text
feature_jsy_kafka_pipeline
feature_jsy_postgres_schema
feature_jsy_data_api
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
</br>