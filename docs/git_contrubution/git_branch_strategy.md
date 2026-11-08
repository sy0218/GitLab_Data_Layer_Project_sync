# 🌿 Git 브랜치 전략 및 개발 워크플로우

> **`Git` 형상관리 워크로드 상세 개요**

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