# 📘 토픽 설정 YAML 작성 가이드

raw 토픽 하나를 파이프라인에 태우려면 `config/topics/<토픽>.yaml` 파일 하나만 쓰면 됩니다. 그 방법을 정리한 문서입니다.
예시는 [topics/raw.qm.qm-chemical.event-logs.yaml](topics/raw.qm.qm-chemical.event-logs.yaml)과 [_codes.yaml](_codes.yaml)에서 가져왔고, 변환 결과와 오류 메시지는 실제 코드를 돌려서 얻은 값입니다.

---

## 1. 파일 구성

```
config/
├── _codes.yaml                                ← 공용 코드사전 (모든 토픽이 같이 씀)
├── samsung_bitmapping.yaml                    ← 저장소별 헤더 비트 번호 (테넌트마다 하나, 8장)
└── topics/
    ├── raw.qm.qm-chemical.batches.yaml        ← 파일 1개 = 토픽 1개
    ├── raw.qm.qm-chemical.event-logs.yaml
    └── … (8개)
```

- **파일 이름 = Kafka raw 토픽 이름**입니다. DQ 규칙 파일(`schemas/raw/<토픽>.schema.json`)과 매퍼 워커의 `RAW_TOPIC`도 같은 이름을 씁니다.
- 매퍼는 **자기 토픽 파일 하나 + `_codes.yaml`** 만 읽습니다. 그래서 파일 하나만 열어도 그 토픽에서 일어나는 일이 전부 보입니다.

---

## 2. 이 파일이 하는 일

```
원천 시스템 → Kafka raw 토픽 → 매퍼 → <tenant>-cdm-topic → 컨슈머 → Postgres / Neo4j
             (= 파일 이름)    ① fields             ② targets
```

| | 키 | 뜻 |
|---|---|---|
| ① | `fields` | 컬럼 이름 / 타입 / 코드값을 어떻게 표준화할지 |
| ② | `targets` | 어느 저장소의 어느 테이블(라벨)에 넣을지 |
| | `kafka_key` | raw 토픽과 cdm 토픽에 넣을 때 쓰는 Kafka 메시지 키(순서 키). 켜고 끌 수 있음 (7장) |

---

## 3. 복사해서 시작하기

```yaml
tenant: samsung                # 회사 → config/<tenant>_bitmapping.yaml 이 있어야 함 (8장)
domain: my_domain              # 도메인
entity: my.item                # 엔티티 이름 → 같은 테넌트 안에서 겹치면 안 됨
id_columns: [id]               # 행 하나를 구분하는 컬럼 (표준화 후 이름)
kafka_key: [id]                # Kafka 메시지 키 → id_columns 안에서 고름, [] = off (7장)

fields:                        # 왼쪽 = Raw 컬럼 / 오른쪽 = { to: 바꿀 이름, type 또는 code }
  item_id:    { to: id, type: string }   # 이름을 id 로 바꾸고 문자열로
  created_at: { type: datetime }         # 이름은 그대로, 타입만
  use_yn:     { code: yn_flag }          # 이름은 그대로, 코드값을 표준값으로

targets:
  - { name: RDB, store: Postgres, table_or_label: myschema.items, conflict_cols: [id] }
```

- 꼭 있어야 하는 키: `tenant` / `domain` / `entity` / `id_columns` / `kafka_key` / `targets` (아직 목적지가 없으면 `targets: []`)
- 선택 키: `fields`, `tz`(이 토픽만 다른 시간대)
- 행 하나의 식별키는 `tenant:domain:entity:id값` 입니다. 예: `samsung:qm_chemical:qm.event:E001`

---

## 4. fields 작성법 ⭐ 가장 중요

### 한 줄 = Raw 컬럼 하나

| 키 | 적는 경우 | 뜻 |
|---|---|---|
| `to` | 이름을 바꿀 때만 | 결과 컬럼 이름. 안 쓰면 Raw 이름 그대로 |
| `type` | `type` / `code` 중 **꼭 하나** | 값 타입 변환 (5장) |
| `code` | 〃 | `_codes.yaml` 코드사전으로 값 표준화 (6장) |

> ✅ 한 줄만 보면 "어떤 이름으로, 어떤 값으로" 저장되는지 다 보이게 하려는 규칙입니다.
> ❌ `type` 과 `code` 를 둘 다 쓰거나, 둘 다 안 쓰면 매퍼가 뜨지 않습니다 (`{ to: id }` 만 적는 것도 안 됨).

### 예시 (event-logs)

```yaml
fields:
  event_id:     { to: id, type: string }   # Raw PK → CDM id
  batch_id:     { type: string }           # FK 는 이름 유지
  ts:           { type: datetime }
  severity:     { code: severity }         # _codes.yaml 의 코드사전
  set_delta:    { type: float }
  message:      { type: string }
```

```
Raw : {"event_id": "E001", "ts": "2026/11/24 09:00:00", "severity": "major",
       "set_delta": "0.5", "message": " temp high ", "extra_col": "kept"}

CDM : {"extra_col": "kept", "id": "E001", "ts": "2026-11-24T09:00:00+09:00",
       "severity": "HIGH", "set_delta": 0.5, "message": "temp high"}
```

- `event_id` → `id`: 이름 변경
- `ts`: 시간대 없는 값이라 Asia/Seoul 기준 ISO 문자열이 됨
- `severity`: 코드사전에서 `major` → `HIGH`
- `set_delta`: 문자열 → 숫자 / `message`: 앞뒤 공백 제거
- `extra_col`: 선언하지 않아 그대로 남지만, **RDB 테이블에는 들어가지 않음** (8장)

### 이름 규칙

- 엔티티 **자기 PK**는 `id`로 바꿉니다. 예: `event_id: { to: id, type: string }`
- **다른 엔티티를 가리키는 FK**는 관계가 보이는 이름을 그대로 둡니다. 예: `batch_id: { type: string }`
- 뜻이 같은 컬럼은 한 이름으로 모읍니다. 예: `instrument_id` → `equipment_id`, `result_unit` / `unit` → `uom`
- ⚠ **같은 결과 이름은 모든 토픽에서 같은 `type` / `code`** 여야 합니다. 예: `ts` 는 어느 토픽에서나 `datetime`.
  어기면 화면 저장이 거부되고 컨슈머가 기동하지 않습니다(9장). 지금 여러 토픽이 같이 쓰는 이름은 아래와 같습니다.

| 결과 이름 | 규칙 | 쓰는 토픽 수 |
|---|---|---|
| `id` | `type: string` | 7 (sensor-timeseries 는 복합 키) |
| `equipment_id` | `type: string` | 5 (control-loop-defs 는 `cv_measurement_equipment_id`, lab-results 는 `instrument_id` 에서 개명) |
| `batch_id` / `unit_id` | `type: string` | 4 / 4 |
| `step_code` / `sensor_tag` / `description` | `type: string` | 2 / 2 / 2 |
| `uom` | `type: string` | 2 (`result_unit`, `unit` 에서 개명) |
| `ts` / `qc_ts` | `type: datetime` | 2 / 2 |
| `severity` | `code: severity` | 2 |

---

## 5. type 별 변환 규칙

| type | 받아 주는 값 | 결과 | 실패하는 값 |
|---|---|---|---|
| `string` | 아무 값 | 앞뒤 공백을 제거한 문자열 | 없음 |
| `int` | `3`, `"3"`, `"3.0"` | `3` | `"3.5"`(소수부 있음), `"abc"`, true/false |
| `float` | `1`, `"0.5"` | `0.5` | `"abc"`, true/false |
| `bool` | `true`/`t`/`1`/`yes`/`y`, `false`/`f`/`0`/`no`/`n` (대소문자 무관), 숫자 0/1 | `true` / `false` | 그 외 (예: `"예"`) |
| `datetime` | ISO8601 (`2026-11-24T09:00:00`, 오프셋 포함 가능), `2026/11/24 09:00:00`, `2026/11/24`, `20261124093000` | `2026-11-24T09:00:00+09:00` | 그 외 형식, 숫자(epoch) |
| `csv` | `"A, B,,A,nan"` | `"A,B"` (공백/빈값/nan/중복 제거, 순서 유지, **문자열**) | 없음 |

- 값이 없거나 빈 문자열이면 모든 타입이 `null`이 됩니다. 필수 여부는 여기서 보지 않고 DQ 규칙(`schemas/raw/`)에서 검사합니다.
- 시간대가 없는 datetime은 `_codes.yaml`의 `tz`(Asia/Seoul) 기준으로 해석합니다. 시간대가 있는 값은 그 시간대로 환산합니다. 토픽 파일에 `tz:`를 적으면 그 토픽만 다른 시간대를 씁니다.
- 변환에 실패한 행은 버려지지 않고 `dlq.raw` 토픽으로 갑니다(사유 `transform_failed`).

---

## 6. code (코드사전, `_codes.yaml`)

```yaml
codes:
  severity:
    LOW:    ["L", "low", "minor"]
    MEDIUM: ["M", "med", "medium", "moderate"]
    HIGH:   ["H", "high", "major", "critical"]
```

- 왼쪽은 **저장될 표준값**, 오른쪽은 Raw에서 들어올 수 있는 **별칭**입니다.
- 앞뒤 공백과 대소문자는 무시하고 비교합니다. `major`와 `MAJOR`는 둘 다 `HIGH`가 됩니다. 표준값(`HIGH`)이 그대로 들어와도 통과합니다.
- 사전에 없는 값(예: `urgent`)은 기본적으로 **거부**되어 `dlq.raw`로 갑니다. 특정 사전만 모르는 값을 그대로 통과시키려면 그 사전 안에 `on_unknown: passthrough`를 적습니다.

  ```yaml
  codes:
    grade:
      on_unknown: passthrough
      A: ["a", "1"]
  ```

- 토픽 파일에서는 `{ code: severity }` 처럼 **사전 이름**만 씁니다. 결과 이름은 `to` 로 따로 정합니다.
- 코드사전을 여러 토픽이 같이 쓰는 이유: 별칭(`urgent`)을 추가할 때 한 곳만 고치면 되게 하려고. 토픽마다 복사해 두면 한쪽만 고쳐져 조용히 어긋납니다.

### 코드값이나 사전을 추가할 때

- ⚠ `_codes.yaml`은 화면에서 고칠 수 없습니다(읽기 전용). **레포에서 고친 뒤 버킷에 넣고, 그 사전을 쓰는 토픽의 매퍼를 재시작**합니다(10장).
- 별칭 하나가 두 표준값에 동시에 걸리면 기동 오류가 납니다.
- `_codes.yaml`에는 `tz` / `on_unknown_code` / `codes` 세 키만 쓸 수 있습니다.

---

## 7. id_columns / kafka_key / conflict_cols

| 키 | 뜻 | 적는 이름 |
|---|---|---|
| `id_columns` | 행 하나를 구분하는 키. `entity_key`(예: `samsung:qm_chemical:qm.event:E001`)를 만듭니다 | **표준화 후 이름** (`to` 를 적용한 이름) |
| `kafka_key` | Kafka 메시지 키(순서 키). 같은 키는 같은 파티션에 들어가 순서가 지켜집니다. `[]` 면 키 없이 보냅니다 | **표준화 후 이름**, `id_columns` 안에서만 |
| `conflict_cols` | Postgres UPSERT 기준. 같은 값이 다시 오면 덮어씁니다 | **표준화 후 이름**, 테이블의 PK/UNIQUE와 같게 |

```yaml
# Raw 의 event_id 를 id 로 바꿨다면
fields:
  event_id: { to: id, type: string }
id_columns: [id]          # ✅
id_columns: [event_id]    # ❌ 바뀌기 전 이름
```

- 보통 `id_columns` / `kafka_key` / `conflict_cols` 를 모두 같게 둡니다.
- 복합 키는 목록으로 적습니다. 예: sensor-timeseries 의 `[batch_id, step_code, equipment_id, sensor_tag, ts]`
- ⚠ **운영 중에는 `id_columns`를 바꾸지 마세요.** `entity_key` 가 바뀌어 같은 행이 다른 엔티티로 잡히고 계보(lineage)가 끊깁니다. 꼭 바꿔야 하면 먼저 협의하세요.

### kafka_key 켜고 끄기

```yaml
kafka_key: [id]          # on  → 같은 id 는 늘 같은 파티션 (보통 id_columns 와 같게)
kafka_key: [batch_id]    # on  → 복합 키 중 일부만: 같은 배치 전체가 한 파티션 (순서 범위가 넓어지고, 큰 배치는 한 파티션으로 쏠림)
kafka_key: []            # off → 파티션 무작위, 순서 보장 없음
kafka_key: off           # ❌ YAML 은 off 를 false 로 읽는다 → 오류 (9장)
```

| 구간 | 메시지 키 (예: `kafka_key: [id]`, Raw `event_id = E001`) |
|---|---|
| 수집기 → raw 토픽 | `E001` → `to` 를 거꾸로 따라가 Raw 이름(`event_id`)의 값을 `:` 로 잇는다 |
| 매퍼 → cdm 토픽 | `samsung:qm_chemical:qm.event:E001` → `kafka_key` 가 `id_columns` 와 같으면 `entity_key` 와 같다 |

- **off 는 한 번 쓰고 끝나는 토픽에만** 씁니다. 같은 엔티티가 다시 오지 않아 지킬 순서가 없을 때입니다. 같은 엔티티가 갱신되는 토픽(배치 상태 등)을 끄면 `RUNNING` 뒤에 온 `DONE` 을 먼저 처리해 옛 값으로 덮일 수 있습니다.
- `id_columns` 안에서만 고르는 이유: 엔티티마다 바뀌는 값(상태 등)이 키에 섞이면 같은 엔티티가 다른 파티션으로 갈립니다.
- Airflow / TCP 는 이 파일을 읽어 키를 만듭니다. **Debezium 은 이 파일을 읽지 않습니다** → 커넥터 JSON 의 `transforms.key.field`(컬럼 1개)가 키입니다. Debezium 토픽(batches / qc-results / event-logs / control-loop-defs)은 `kafka_key` 를 지금 값 그대로 두세요.
- ⚠ **운영 중에 바꾸면 (on/off 포함) 바꾸는 순간의 앞뒤 메시지가 다른 파티션에 놓여 그 경계에서 순서가 깨집니다.** 바꿔야 하면 그 토픽의 lag 이 0 일 때 바꾸고 재시작합니다(10장).

---

## 8. targets

```yaml
targets:
  - { name: RDB,      store: Postgres, table_or_label: equipment.test_event_logs, conflict_cols: [id] }
  - { name: GRAPH_DB, store: Neo4j,    table_or_label: Event }
```

| 키 | 뜻 |
|---|---|
| `name` | 타겟 이름. 한 엔티티 안에서 유일해야 합니다. 관례상 `RDB` / `GRAPH_DB` |
| `store` | `Postgres` 또는 `Neo4j` |
| `table_or_label` | Postgres는 `스키마.테이블`, Neo4j는 노드 라벨 |
| `conflict_cols` | Postgres만 씁니다. UPSERT 기준 컬럼 (7장) |

- 지금은 검증 단계라 RDB 테이블에 `test_` 접두어를 씁니다. 운영 전환 때 실서비스 테이블명으로 바꿉니다.

### store 이름은 비트 매핑에 있어야 합니다

매퍼는 `targets` 의 `store` 로 메시지 헤더 `store_mask` 를 만듭니다. 컨슈머는 이 헤더에서 자기 비트만 보고, 내 것이 아니면 메시지를 풀지 않고 건너뜁니다.
비트 번호는 테넌트마다 `config/<tenant>_bitmapping.yaml` 이 정합니다.

```yaml
width_bytes: 8        # 헤더 길이 고정 → 저장소 64개까지 (바꾸면 하위 호환이 깨짐)

stores:
  Postgres: 0
  Neo4j:    1
  Iceberg:  2
```

- `targets` 의 `store` 는 여기 있는 이름과 **대소문자까지** 같아야 합니다. 없으면 매퍼가 뜨지 않습니다.
- 번호는 중복 금지, `0 ~ width_bytes×8-1` 범위. 저장소를 바꿀 때 번호를 다시 써도 됩니다(`Postgres: 0` → `MySQL: 0`) — 무엇을 적재할지는 봉투의 `targets` 가 한 번 더 확인합니다.
- 새 테넌트는 이 파일을 RustFS 에 먼저 시드해야 그 테넌트의 매퍼 / 컨슈머가 뜹니다.

### Postgres: YAML만 쓰면 됩니다

`fields`가 있으면 코드 작업 없이 자동으로 적재됩니다. 대신 아래 두 가지를 지켜야 합니다.

1. **넣고 싶은 컬럼은 모두 `fields`에 선언합니다.** 선언하지 않은 컬럼은 적재되지 않습니다. 바꿀 것이 없어도 `{ type: string }`처럼 적어 두세요.
2. **테이블은 미리 만들어 둡니다.** 컬럼은 `entity_key` + `fields` 결과 이름 전부 + `ingest_ts`입니다.

```sql
-- 3장 예시에 맞는 테이블
CREATE TABLE myschema.items (
  entity_key  TEXT NOT NULL,
  id          TEXT PRIMARY KEY,                    -- conflict_cols
  created_at  TIMESTAMPTZ,
  use_yn      TEXT,
  ingest_ts   TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

| type | 컬럼 타입 |
|---|---|
| `string`, `csv`, `code` | `TEXT` |
| `int` | `INTEGER` / `BIGINT` |
| `float` | `DOUBLE PRECISION` |
| `bool` | `BOOLEAN` |
| `datetime` | `TIMESTAMPTZ` |

- 테이블에 없는 컬럼을 `fields`에 선언하면 기동은 되지만 INSERT 할 때 실패해 DLQ로 갑니다.
- 실제 예시는 [test/cdm_test_tables.sql](../test/cdm_test_tables.sql)에 있습니다.

### Neo4j: 개발자 코드가 먼저 있어야 합니다

노드와 관계를 어떻게 만들지는 YAML로 표현할 수 없습니다. 그래서 `cdm_consumer_graph/preprocess/`에 엔티티별 코드(`@prep("<entity>", "<name>")`)가 있어야 합니다.

> ⚠ **순서: 전처리 코드 배포 → 그다음 targets에 Neo4j 추가.**
> 반대로 하면 graph 컨슈머가 `YAML↔칸 불일치` 오류로 뜨지 않습니다. 잘 모르겠으면 Postgres 타겟만 먼저 넣으세요.

---

## 9. 자주 나는 오류

저장할 때(화면) 또는 매퍼 / 컨슈머가 뜰 때 아래 메시지가 나옵니다.

| 오류 메시지 | 원인 | 고치는 법 |
|---|---|---|
| `type 과 code 중 하나만 적어야 함` | 한 줄에 `type`·`code` 를 둘 다 쓰거나 둘 다 안 씀 (`{ to: id }` 만 적은 경우 포함) | 둘 중 하나만 |
| `알 수 없는 키 ['tyep'] — 허용: ['code', 'to', 'type']` | fields 한 줄의 키 오타 (옛 `cdm_field` 도 여기서 걸림) | `to` / `type` / `code` 만 가능 |
| `알 수 없는 키 ['entities'] — 허용: ['domain', 'entity', …]` | 파일 최상위 키 오타, 또는 옛 도메인 형식(`entities:`) | 허용 목록의 키만. 옛 형식은 토픽마다 파일로 나눈다 |
| `['targets'] 키가 필요함` | 필수 키 누락 | `tenant` / `domain` / `entity` / `id_columns` / `kafka_key` / `targets` 다 적기 (목적지가 아직 없으면 `targets: []`) |
| `kafka_key ['severity'] 는 id_columns 안에서만 고를 수 있음 (id_columns: ['id'], …)` | `id_columns` 에 없는 컬럼을 키로 고름 | `id_columns` 중에서 고르기 (7장) |
| `kafka_key 는 리스트여야 함 → 끄려면 [] (False, …)` | `kafka_key: off` 라고 씀 (YAML 은 off 를 false 로 읽음) | `kafka_key: []` |
| `kafka_key 가 없음 → config/topics/<토픽>.yaml 에 추가할 것` (수집 DAG / TCP 로그) | 화면 검증을 거치지 않고 레포에서 넣은 파일에 `kafka_key` 가 빠짐 | `kafka_key` 를 추가해 다시 넣기 |
| `알 수 없는 type 'integer'` | 없는 타입 이름 | `string` `int` `float` `bool` `datetime` `csv` 중 하나 |
| `미정의 코드사전 참조 'sev' — _codes.yaml codes 확인` | `_codes.yaml` 에 없는 사전 이름 | 철자 확인, 또는 `_codes.yaml`에 추가 (6장) |
| `출력 이름 충돌 'unit_id' ← 'unit_id', 'equipment_id'` | 두 Raw 컬럼이 같은 결과 이름이 됨 | 하나는 다른 이름으로 |
| `개명 체인 금지 — 'batch_id' 의 출력 'ts' 이 다른 선언 필드의 raw 이름과 겹침` | A→X 로 바꿨는데 X 도 Raw 컬럼으로 선언됨 | 다른 결과 이름으로 |
| `id_columns ['event_id'] 가 fields 의 출력 이름에 없음` | 바뀌기 전 이름을 적음 | 표준화 후 이름으로 (7장) |
| `target 'RDB' conflict_cols ['event_id'] 가 fields 의 출력 이름에 없음` | 위와 같음 | 위와 같음 |
| `'severity' 의 규칙이 토픽마다 다름: …claims = type: string, …event-logs = code: severity` | 같은 결과 이름을 토픽마다 다른 규칙으로 씀 | 기존 토픽과 같은 `type` / `code` 로 (4장 표) |
| `entity 중복 'qm.event' (tenant='samsung'): …claims, …event-logs` | 같은 테넌트의 두 토픽 파일이 같은 `entity` | 하나를 다른 이름으로 (파일 복사로 시작할 때 자주 남) |
| `samsung: store 'Postgress' 가 비트 매핑에 없음` | `targets` 의 `store` 오타, 또는 매핑에 없는 저장소 | 8장 비트 매핑의 이름과 똑같이 (또는 매핑에 추가) |
| `'tenant'/'entity'/'targets' 키가 필요함: …` | 컨슈머 기동 검증에서 필수 키 누락 | `tenant` 까지 다 적기 |
| `_codes.yaml 에 알 수 없는 키 ['common_fields']` | `_codes.yaml` 에 다른 키가 섞임 | `tz` / `on_unknown_code` / `codes` 만 |

데이터를 처리하다 나는 오류(`float 캐스팅 불가: 'abc'`, `코드사전 'severity' 미등록 값: 'urgent'`, `datetime 파싱 실패: '어제'` 등)는 해당 행만 `dlq.raw`로 보내고 파이프라인은 계속 돕니다.

---

## 10. 저장하고 반영하기

### 저장

**방법 A. 화면 (권장)** → 데이터 저장소 › **데이터레이어 객체** › 토픽 설정
- 저장할 때 매퍼가 뜰 때와 똑같은 검증 + 토픽끼리의 규칙(4장 ⚠)을 봅니다. 오류가 있으면 저장되지 않고 원본도 그대로입니다.
- `토픽 추가`에 Kafka raw 토픽 이름을 넣으면 뼈대가 만들어집니다. `domain` / `entity` 를 바꾸고 `fields` 를 채우세요. `targets: []`는 비어 있습니다.

**방법 B. 레포** → `config/topics/` 를 고친 뒤 버킷에 넣습니다(301-rustfs README의 '버킷' 절차).
- ⚠ 화면에서 고친 뒤 레포에서 다시 넣으면 **레포 내용이 덮어씁니다.** 화면에서 고쳤다면 레포에도 똑같이 반영하세요.
- `_codes.yaml`은 방법 B로만 바꿀 수 있습니다.

### 재시작 (꼭 해야 함)

매퍼와 컨슈머는 **뜰 때 한 번만** 설정을 읽습니다. 저장만 하면 반영되지 않습니다.

```bash
# 고친 토픽의 매퍼만 → 모듈 이름은 이 목록에서 (예: raw.qm.qm-chemical.event-logs → qm_chemical_event_logs)
kubectl -n data-layer get deploy -l app=cdm-mapper -L cdm.mapper/module
kubectl -n data-layer rollout restart deploy -l cdm.mapper/module=qm_chemical_event_logs
kubectl -n data-layer rollout restart deploy -l app=cdm-mapper                              # _codes.yaml 을 고쳤으면 매퍼 전부
kubectl -n data-layer rollout restart deploy -l app.kubernetes.io/component=cdm-consumer    # 컨슈머 3개
```

`fields`나 `targets`를 바꾸면 RDB 컨슈머가 적재할 컬럼 목록도 바뀌므로 매퍼와 컨슈머를 **둘 다** 재시작합니다.

`kafka_key` 를 바꾸면 키를 만드는 쪽만 재시작합니다 → 그 토픽의 매퍼 + TCP 수집기. Airflow 는 실행마다 새로 읽어서 다음 실행부터 바로 반영되고, 컨슈머는 키를 읽지 않아 재시작할 필요가 없습니다.

```bash
kubectl -n data-layer rollout restart deploy -l cdm.mapper/module=qm_chemical_event_logs
kubectl -n data-layer rollout restart deploy tcp-socket-collector
```

### 새 토픽이라면 YAML 말고도 필요한 것

- [ ] Kafka raw 토픽 생성 (301-kafka `topics`)
- [ ] DQ 규칙 `schemas/raw/<토픽>.schema.json` 등록. 없으면 매퍼가 뜨지 않습니다
- [ ] 매퍼 워커 `data_layer_mappers/<모듈>.py`(`RAW_TOPIC` = 토픽 이름) + 307-pipeline `mapper.modules`
- [ ] Postgres 테이블 생성 (8장)
- [ ] (Neo4j를 쓰면) 전처리 코드 먼저
- [ ] (새 테넌트라면) `config/<tenant>_bitmapping.yaml` 시드 + 301-kafka `topics` 에 `<tenant>-cdm-topic`·`dlq-cdm-consumer-{rdb,graph,warehouse}-<tenant>` + 307-pipeline `consumer.tenants`

자세한 순서는 [../README.md](../README.md)의 '토픽/엔티티 추가 절차'를 보세요.

---

## 11. 저장 전 체크리스트

- [ ] 파일 이름이 Kafka raw 토픽 이름과 같다
- [ ] `fields` 한 줄마다 `type` / `code` 중 **하나**가 있다
- [ ] `id_columns` / `kafka_key` / `conflict_cols` 는 **표준화 후 이름**(`to` 적용 후)이다
- [ ] `kafka_key` 는 `id_columns` 안에서 골랐다. 끄려면 `[]` 이고, 같은 엔티티가 갱신되는 토픽은 켜 두었다
- [ ] 다른 토픽에도 있는 결과 이름은 **같은 `type` / `code`** 다 (4장 표)
- [ ] `entity` 가 같은 테넌트의 다른 토픽과 겹치지 않는다
- [ ] `targets` 의 `store` 가 비트 매핑에 있는 이름이다
- [ ] RDB에 넣을 컬럼은 **전부** `fields`에 선언했다
- [ ] 테이블 컬럼 = `entity_key` + `fields` 결과 이름 + `ingest_ts`, PK = `conflict_cols`
- [ ] Neo4j 타겟은 전처리 코드가 먼저 배포됐다
- [ ] 저장한 뒤 매퍼와 컨슈머를 재시작했다
