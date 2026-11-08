# 🌐 `MetalLB` 모니터링

> **MetalLB의 VIP 광고 상태, 노드 네트워크 상태 및 장애 조치 과정을 관측하여 ↷   
> "시스템의 가용성과 장애 원인을 파악" 합니다.**

- 기준: `MetalLB` `v0.16.1` / `L2` 모드 / 소스 + `dev` 클러스터 실측
- 검증일: `2026-11-07`

---

## 1️⃣ `MetalLB` 모니터링 목적

> **온프레미스 환경에서는 `MetalLB` 가 `LoadBalancer` 리소스의 `VIP` 를 할당하고,  
> `MetalLB` `L2` 모드에서는 `ARP` 를 통해 `VIP`의 소유 노드를 외부 네트워크에 알립니다.**

- `MetalLB` 는 여기까지 담당하며, 실제 패킷은 `Cilium eBPF` 가 실제 파드로 전달합니다.

```text
클라이언트 요청
   │
   ├── ARP "192.168.0.240 누구?"
   │
   ▼
소유 노드(ap) eth0 응답  ← MetalLB Speaker
   │
   ▼
Cilium eBPF → 파드
```

> **즉, `VIP` 에 문제가 생기면 → `LoadBalancer` 를 사용하는 쿠버네티스 모든 리소스가 끊길 수 있습니다.  
> 따라서 다음 세 가지 관점에서 관측성을 확보합니다. ↷**

| 구분 | 관측 목적 |
|---|---|
| **상태 관측** | `Controller` / `Speaker` / `LAN NIC` 의 정상 동작 여부 확인 |
| **동작 관측** | `VIP` 소유 노드 변경 및 장애 조치 과정 추적 |
| **장애 관측** | `VIP` 전달 불가, 설정 거부 및 `IP` 할당 실패 감지 |

---

## 2️⃣ `MetalLB` 모니터링 아키텍처

```text
MetalLB Controller ─┐
                    ├── VIP 할당 / 설정 상태
MetalLB Speaker ────┤   VIP 광고 / 소유 노드(노드마다 1개)
                    │   LAN NIC 연결 상태 (node_exporter 내장)
Alloy ──────────────┘   
        │
        ▼
   Prometheus
   60초마다 수집 / 시계열 저장
        │
        ▼
     Grafana
   대시보드 / 알림 규칙 6개
        │
        ▼
     Discord
   장애 발생 / 복구 알림
```

- `Prometheus`는 `Pod Service Discovery`로 `Controller`와 노드별 `Speaker`를 자동으로 탐색합니다.
- `9120` `HTTPS` 와 `ServiceAccount` 토큰을 사용하여 메트릭을 수집합니다.
  - 따라서 노드가 추가되어도 수집 설정을 별도로 수정할 필요가 없습니다.
- `Alertmanager` 대신 `Grafana Alerting`을 사용합니다.
- 알림 규칙 / 연락처 / 정책은 파일로 `Grafana` 이미지에 포함하여 코드로 관리합니다

---

## 3️⃣ `MetalLB` 핵심 관측 항목

| 대상 | 장애 발생 시 영향 | 주요 메트릭 (`metallb_` 생략) |
|---|---|---|
| **Controller** | 기존 VIP는 유지되지만 새 VIP 할당 및 설정 변경 불가 | `up`, `allocator_addresses_in_use_total` (할당 수), `k8s_client_update_errors_total` (할당/처리 실패) |
| **Speaker** | 소유 노드의 Speaker가 죽으면 VIP 장애. 다른 LAN 노드가 넘겨받을 수 있음 | `up`, `speaker_announced` (광고 의도 / 소유 노드) |
| **소유 노드 LAN NIC** | VIP 장애 및 장애 조치 실패 | `node_network_carrier{device="eth0"}` |
| **설정 (IPAddressPool 등)** | 잘못된 설정은 거부되고 이전 설정으로 계속 동작 | `k8s_client_config_stale_bool`, `k8s_client_config_loaded_bool` |
| **VIP** | 소유 노드 변경은 장애 조치, 여러 노드 소유는 Split-brain | VIP별 소유 노드 수 / 소유 이력 |

### 🤔 왜? 이렇게 관측하지?

| 관측 관점 | 확인해야 하는 이유 |
|---|---|
| **할당** | VIP가 정상적으로 할당되어야 외부에서 접근할 진입점이 생김 |
| **광고** | VIP가 할당되어도 LAN에 광고되지 않으면 외부 장비가 VIP의 위치를 알 수 없음 |
| **전달** | VIP를 광고하는 노드의 NIC가 끊기면 실제 패킷 전달이 불가능함 |
| **설정** | 설정 변경이 거부되면 의도한 IP Pool 및 광고 정책이 반영되지 않음 |
| **장애 조치** | 소유 노드 변경 여부와 중복 소유 여부를 확인해야 정상적인 인계와 Split-brain을 구분할 수 있음 |

> **핵심: `VIP` 할당 → 네트워크 광고 → 실제 패킷 전달 → 장애 조치까지 연결해서 관측해야  
> `MetalLB` 의 실질적인 가용성을 판단할 수 있습니다.**

---

## 4️⃣ `LAN` 노드 통합 관리

> `lan_nodes` 를 `Terraform` 변수로 정의하고 `Kubernetes` 노드에 공통 라벨을 적용합니다.

```text
102-ingress/terraform.tfvars

lan_nodes = ["ap"]
        │
        ▼
  kubernetes_labels
        │
        ▼
  data-layer.io/lan=true
        │
        ├── MetalLB
        │   └── L2Advertisement nodeSelector
        │       → VIP 광고 후보 노드
        │
        ├── ingress-nginx
        │   └── nodeSelector
        │       → 외부 트래픽 처리 노드 (.240 수신)
        │
        └── Prometheus
            └── attach_metadata
                → lan="true" 라벨
                → 알림 / 대시보드 판정 대상
```

- 노드 추가 / 제외는 `lan_nodes` 목록만 수정하면 됩니다.
  - 라벨 기반 구성은 향후 여러 `LAN` 노드가 존재하는 운영 환경을 대비한 것입니다.
- 즉, 프로메테우스는 `lan=true` 라벨을 기준으로 모니터링 대상을 관리합니다.

---

## 5️⃣ `Grafana` 대시보드 및 알림

### 📊 대시보드 구성

| 구분 | 주요 관측 항목 |
|---|---|
| **VIP** | 나가지 못하는 VIP 수 (0 = 정상) / 인계 가능한 LAN 노드 / 현재 소유 노드 / 소유 이력 |
| **LAN 노드** | Speaker 상태 / NIC 연결 상태 / ARP 응답 |
| **Controller** | 실행 상태 / 설정 상태 / 처리 실패 (10분) |
| **리소스** | CPU / 메모리 / 재시작 횟수 |

### 🚨 장애 알림 규칙

| 알림 | 감지 조건 | 대기 (`for`) | 등급 |
|---|---|---|---|
| **`A1`** | 할당된 VIP 중 LAN NIC가 살아 있는 소유 노드가 없는 VIP 발생 | 1m | Critical |
| **`A2`** | 동일 VIP를 여러 노드가 소유 (Split-brain, LAN 노드 2대 이상일 때) | 3m | Critical |
| **`A3`** | LAN 노드의 Speaker 다운 또는 LAN NIC 연결 끊김으로 넘겨받을 수 없는 노드 발생 | 5m | Warning |
| **`A4`** | 정상 응답하는 Controller가 0개 | 5m | Warning |
| **`A5`** | 설정 거부 (적용 실패 → 이전 설정으로 동작 중) | 5m | Warning |
| **`A6`** | 최근 10분 내 할당/처리 실패 발생 (`AllocationFailed` 등) | 즉시 | Warning |

---

## 6️⃣ 알림 검증 결과

> **검증 기준: 2026-11-07 / `dev` 클러스터**

- `VIP` 자체를 건드리지 않고 발생시킬 수 있는 `A6` / `A4`를 통해 `Discord`까지 알림 전달을 검증했습니다.

### A6. 할당/처리 실패

```text
11:08:47  IP를 지정하지 않은 LoadBalancer Service 생성
11:08:57  AllocationFailed "no available IPs"
11:09:38  Firing
11:09:55  Discord FIRING        ← 생성 68초 뒤
11:10:18  Service 삭제
11:18:41  Normal                ← 최근 10분 창이 지나서
11:19:55  Discord RESOLVED
```

### A4. `Controller` 없음

```text
11:20:02  Controller replicas 0
11:26:25  Firing                ← 대기 5분
11:26:51  Discord FIRING        ← 중단 6분 49초 뒤
11:27:05  replicas 1
11:31:51  Discord RESOLVED
```

- `A6`: `VIP` 할당 실패 감지 및 `Discord FIRING` / `RESOLVED` 전달 확인
- `A4`: `Controller` 중단 감지 및 복구 알림 전달 확인
- `A1`: `Controller`가 중단되어도 `VIP` 소유 노드 `ap`가 유지되며, `A1` 오탐 없이 정상 동작 확인

> **`A1` / `A2` / `A3`: `dev` 환경에서 실제 장애를 발생시키면 `VIP`가 끊기고 `Grafana` 접속도 영향을 받으므로,  
> 알림 식의 논리만 확인했습니다. 실제 장애 시험은 운영 리허설에서 진행합니다.**

---