# 🌐 MetalLB 모니터링 (VIP 광고)

> **외부 진입점 VIP(`.240` ingress / `.241` PostgreSQL)가 실제로 나가고 있는지 → 수집 / 대시보드 / 알림(Discord)으로 본다.**
> 기준: MetalLB `v0.16.1`(L2 모드) 소스 + dev 클러스터 실측, 2026-11-07.

---
</br>

## 1️⃣ 왜 MetalLB 를 보나

- 온프레미스에는 클라우드 LB 가 없다 → **MetalLB 가 VIP 를 맡는다**
- VIP 가 죽으면 → `data-layer-*` 웹 UI 전부(Grafana / Airflow / Harbor / Argo CD …) + PostgreSQL 외부 접속이 같이 끊긴다
- MetalLB 는 **ARP 로 "VIP 는 이 노드에 있다"고 알리는 것까지만** 한다 → 실제 패킷은 Cilium eBPF 가 파드로 보낸다

```text
사용자 PC ──ARP "192.168.0.240 누구?"──▶ 주인 노드(ap) eth0 MAC 으로 응답   ← MetalLB speaker
    │
    ▼ 패킷은 ap 의 eth0 로
Cilium eBPF LB (kube-proxy 대체)
    ├─ .240:80/443 ──▶ ingress-nginx (ETP=Local) ──Host 헤더──▶ 각 서비스
    └─ .241:5432   ──▶ PostgreSQL primary (ETP=Cluster)

MetalLB controller = 풀에서 VIP 할당 (.240 / .241, /32, autoAssign=false)
```

- **VIP 주인 선출** = 후보(LAN 노드 라벨 ∩ speaker 생존 ∩ ETP=Local 이면 ingress 파드 있는 노드) 중 `sha256(노드#VIP)` 1등
- **지금(dev)** = LAN NIC(eth0)가 있는 노드가 ap 하나 → 두 VIP 모두 ap, 넘김 없음(s1 / s2 는 ap 위 VM)

---
</br>

## 2️⃣ 무엇을 보나

| 구성요소 | 고장 나면 | 보는 메트릭 |
|---|---|---|
| **Controller** (1개) | 지금 VIP 는 유지 / 새 VIP 할당과 MetalLB 설정 변경(웹훅 `failurePolicy=Fail`)이 막힌다 | `up`, `metallb_allocator_addresses_in_use_total`, `metallb_k8s_client_update_errors_total` |
| **Speaker** (노드마다) | 주인 노드의 speaker 가 죽으면 dev 는 VIP 장애 / 운영은 다른 LAN 노드가 넘겨받는다 | `metallb_speaker_announced`(누가 주인인지), `up`, `config_stale_bool` |
| **주인 노드 LAN NIC** | VIP 장애 — **운영에서도 넘김이 안 일어난다** | `node_network_carrier{device="eth0"}`(Alloy) |
| **memberlist** (운영) | 갈라지면 한 VIP 에 주인 2대(split-brain) | 전용 메트릭 없음 → "VIP 별 주인 수"로 본다 |

---

### 함정 (소스 / 실측으로 확인)

| 함정 | 근거 | 그래서 |
|---|---|---|
| `metallb_speaker_announced` 는 **"하려는 상태"** — 주인 노드에 LAN NIC 가 없어도 1, 광고를 거두면 0 이 아니라 시계열이 사라진다 | `speaker/main.go:58`(Help "desired state"), `layer2_controller.go:138-143` | `== 0` 알림은 영원히 안 울린다 → **개수 비교 + LAN NIC 조인**으로 판정 |
| **LAN NIC 만 끊기면 넘김이 없다** — memberlist 는 InternalIP(eth1)로 생존을 보고, 선출은 NIC 를 안 본다 | `METALLB_ML_BIND_ADDR=status.podIP`, `layer2_controller.go:97-101` | 주인 노드 NIC 상태를 따로 본다(A1) |
| 풀이 `/32` 라 사용률은 **항상 100%** | 라이브 풀 2개 | 차트 기본 "풀 고갈" 알림은 쓰지 않는다 |
| GARP 카운터는 **넘김 신호가 아니다** — 서비스를 다시 맞출 때마다 오른다 | `announcer.go:258-260`, dev 는 넘김 0번인데 1000+ | 넘김은 "VIP 주인 이력"으로 본다 |
| 할당 실패는 `controller_runtime_reconcile_errors` 가 아니라 **`metallb_k8s_client_update_errors_total`** 에만 잡힌다 | `service_controller.go:110-113` | A6 는 이 카운터로 |
| 클러스터 안에서 VIP 로 접속하면 **ARP 를 안 탄다** | `cilium-dbg service list` 에 .240 / .241 LoadBalancer 항목 | 클러스터 안 탐침으로는 LAN 쪽 VIP 장애를 못 잡는다 |

---
</br>

## 3️⃣ 수집 (Prometheus)

- 잡 `metallb` — `metallb-system` 의 포트 `metricshttps`(9120)를 pod SD 로 찾는다 → **controller 1 + 노드마다 speaker** (노드가 늘면 자동)
- **HTTPS(자체 서명 → `insecure_skip_verify`) + SA 토큰** — 토큰이 없으면 401
- `honor_labels` — announced 의 자체 `node` 라벨 유지 / `attach_metadata.node` — 노드 라벨을 `lan` 라벨로 붙인다
- 수집 간격은 전역 60초

### LAN 노드 = 노드 라벨 하나 (여러 대 대비)

```text
102-ingress  lan_nodes = ["ap"]  ──kubernetes_labels──▶  data-layer.io/lan=true
   ├─▶ L2Advertisement nodeSelector     VIP 후보
   ├─▶ ingress-nginx nodeSelector       ETP=Local → ingress 파드가 있는 LAN 노드만 .240 을 받는다
   └─▶ Prometheus attach_metadata       lan="true" → 알림 / 대시보드
```

- MetalLB / ingress / 모니터링이 **같은 라벨**을 본다 → 노드가 늘어도 "VIP 후보" 집합이 어긋나지 않는다
- 노드 추가 / 제외 = `terraform.tfvars` 의 `lan_nodes` 목록만 고친다

---
</br>

## 4️⃣ 대시보드 (Grafana `MetalLB · VIP 모니터링`)

| 행 | 핵심 패널 |
|---|---|
| 🎯 VIP 상태 | **나가지 못하는 VIP**(0 이면 정상) / 넘겨받을 수 있는 LAN 노드(dev 1 = 주황) / VIP 별 주인 / VIP 주인 이력 |
| 🧩 LAN 노드 | speaker UP·DOWN / LAN NIC UP·DOWN / ARP 응답(초당) |
| ⚙️ Controller / 설정 | Controller / 설정 상태(stale · loaded) / 처리 실패(10분) / 풀 사용량(정보용) |
| 📦 리소스 | CPU / 메모리 / 재시작 |

- 변수 `lan_if`(= 102 `lan_interface`) — 운영에서 NIC 이름이 바뀌면 여기 한 곳
- 수집 60초 → rate 는 `[5m]` 고정, 1분보다 짧은 변화는 안 보인다

---
</br>

## 5️⃣ 알림 (Grafana → Discord)

| 알림 | 뜻 | for | 등급 |
|---|---|---|---|
| A1 VIP 가 나갈 길 없음 | 할당된 VIP 수 − "LAN NIC 가 살아 있는 노드가 주인"인 VIP 수 > 0 | 1m | critical |
| A2 VIP 주인 2대 이상 | split-brain (LAN 노드가 둘 이상일 때만) | 3m | critical |
| A3 넘겨받을 수 없는 LAN 노드 | LAN 노드의 speaker 다운 또는 LAN NIC 끊김 | 5m | warning |
| A4 Controller 없음 | 새 할당 / 설정 변경 불가 | 5m | warning |
| A5 설정 거부 | 잘못된 CR → 이전 설정으로 동작 중 | 5m | warning |
| A6 할당·처리 실패 | AllocationFailed 등 | 0s | warning |

```text
values.common.yaml  global.secrets.discordWebhookUrl
  ↓ helm upgrade data-layer-base
Secret data-layer-secrets  DISCORD_WEBHOOK_URL
  ↓ envFrom (Grafana 기동 때만 읽는다)
contactpoints.yaml  webhook + Discord JSON 페이로드
  ↓
CI/CD 알림과 같은 채널 → 봇 이름 "Grafana 짱짱이"
```

- 규칙 / 연락처 / 정책은 **Grafana 이미지에 구운 파일**(Alertmanager 없음) → 정책: 30초 모아 보냄 / 새 알림 5분 간격 / 계속 울리면 6시간마다 / 해제 알림도 보냄
- 식(A)은 값만 내고 threshold(C)가 판정 → 정상일 때도 0 이 나와 "데이터 없음"과 구분된다
- A1 은 할당 수를 `last_over_time(…[1h])` 로 기억 → controller 가 죽어도 A1 이 조용해지지 않는다

---
</br>

## 6️⃣ 시험 (2026-11-07, UTC)

> dev 에서 안전하게 일으킬 수 있는 A6 / A4 만. Discord 전송 4번 모두 오류 없음(Grafana 전송 기록 `lastNotifyAttempt`).

```text
A6 할당·처리 실패
  11:08:47  IP 를 지정하지 않은 LB Service 생성 → 11:08:57 AllocationFailed "no available IPs"
  11:09:38  Firing (controller 인스턴스만)            ← 생성 51초 뒤
  11:09:55  Discord FIRING
  11:10:18  Service 삭제
  11:18:41  Normal (최근 10분 증가량 → 약 10분 뒤)
  11:19:55  Discord RESOLVED (묶음 간격 5분 눈금)
A4 Controller 없음
  11:20:02  controller replicas 0
  11:21:23  Pending → 11:26:25 Firing (for 5m)
  11:26:51  Discord FIRING                            ← 줄이고 6분 49초 뒤
  11:27:05  replicas 1 → 11:27:37 Normal
  11:31:51  Discord RESOLVED
그동안 A1 은 내내 0 → controller 가 없어도 거짓 알림 없음 / 두 VIP 주인 ap 그대로
```

- A1 / A2 / A3 는 dev 에서 일으키면 실제 VIP 장애라(Grafana 접속도 .240) 식 논리만 확인 → 운영 리허설에서 본다

---
</br>

## 7️⃣ 진행 중 만난 문제

| 문제 | 원인 | 해결 |
|---|---|---|
| Discord Test 가 `400 {"embeds": ["0"]}` | `type: discord` 는 링크 카드 url 에 Grafana 자기 주소(`http://data-layer-grafana/alerting/list`)를 넣는다 → 점 없는 호스트라 Discord 가 거절, 끄는 설정 없음 | **webhook 연락처 + `payload.template`** 으로 링크 없는 Discord JSON 을 직접 만든다 |
| A6 가 안 울림 | 규칙 고정 라벨 `component: metallb` 가 결과 라벨 `component`(controller / speaker)를 덮어써 **두 결과가 한 인스턴스로 합쳐짐** | 고정 라벨을 `subsystem` 으로 변경 |
| 템플릿 변수가 사라질 뻔함 | Grafana 는 프로비저닝 파일 문자열을 환경변수로 치환한다 (`$DISCORD_WEBHOOK_URL` 이 동작하는 이유) | 템플릿 변수의 `$` 는 `$$` 로 적는다 |

---
</br>

## 8️⃣ 운영(LAN 노드 여러 대)으로 갈 때

- **넘김 시간** — speaker 정상 종료 1초 미만 / 노드 급사 약 5~9초(memberlist 기본값, dev 실측 suspect → dead 4초)
- **되돌아감** — 해시 1등이 주인이라 원래 노드가 돌아오면 VIP 도 돌아간다 → 점검 한 번에 VIP 가 2번 움직인다
- **노드 추가는 점검 시간에** — 새 노드가 해시 1등인 VIP 는 그쪽으로 옮겨간다 / 목록에서 빼면 후보 제외(점검 전 VIP 를 미리 옮기는 방법)
- **LAN NIC 이름 통일** — `lan_interface` = 알림 A1·A3 의 `eth0` = 대시보드 `lan_if` = Cilium `devices`
- **ingress** — `ingress_replicas` ≥ 2 + 노드 분산(anti-affinity) → 없으면 .240 이 넘어갈 곳이 없다
- **방화벽** — Prometheus → 각 노드 9120 / 노드끼리 7946 tcp·udp(memberlist)
- **리허설** — speaker 파드 삭제 / LAN 케이블 / 7946 차단 → A1 / A2 / A3 실제 시험

---
</br>

## 📁 파일 위치

| 무엇 | 파일 |
|---|---|
| LAN 노드 라벨 / VIP 풀 / L2 광고 / ingress | `Infrastructure-as-Code-Terraform.kubernetes/102-ingress/` |
| 수집 잡 | `Infrastructure-as-Code-Terraform.kubernetes/302-monitoring/templates/configmap-prometheus.yaml` |
| 대시보드 | `data_pipeline/data_layer_grafana/provisioning/dashboards/metallb.json` |
| 알림 규칙 / 연락처 / 정책 | `data_pipeline/data_layer_grafana/provisioning/alerting/` |
| Discord 웹훅 URL | `values.common.yaml` → `300-data-layer-base` 공용 Secret |
| 운영 절차 (URL 교체 / 확인 / 되돌리기) | `Infrastructure-as-Code-Terraform.kubernetes/302-monitoring/README.md` '알림' |

> **핵심: VIP 는 "MetalLB 가 주인이라고 말하는 것"과 "주인 노드의 LAN NIC 가 살아 있는 것"을 함께 봐야 실제로 나가는지 알 수 있다.**
>
> **LAN 노드는 노드 라벨 하나로 정의해 MetalLB / ingress / 모니터링이 같은 집합을 보게 한다 → 여러 대로 늘려도 규칙을 고치지 않는다.**

---
