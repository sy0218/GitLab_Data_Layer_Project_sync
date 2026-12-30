# ☸️ `Terraform` + `Helm` 기반 `Kubernetes` 배포 자동화 (`IaC`)

**`Kubernetes` 리소스를 코드로 선언하고,
`Data Pipeline Stack` 을 자동으로 배포/관리하기 위한 `IaC` 프로젝트 입니다.**

`Infrastructure as Code(IaC)` 기반으로 **클러스터 위의 애플리케이션을 코드로 관리하여 동일한 환경을 언제든 재현**할 수 있으며, **기능별로 구성 요소를 분리해 필요한 부분만 독립적으로 배포하고 관리할 수 있도록 표준화된 배포 체계를 제공**합니다.

플랫폼과 애플리케이션의 **변경 주기와 관리 목적이 다르기 때문에 도구를 분리**합니다.
- **Terraform → 플랫폼 기본 구성**  
- **Helm → 쿠버네티스 애플리케이션 배포**
- **ArgoCD → GitOps 기반 애플리케이션 지속 배포/상태 동기화**

---
</br>

## ✨ 도구를 나누는 기준

| 구간 | 대상 | 도구 | 목적 |
|---|---|---|---|
| `100 ~ 200` | `Storage` / `LoadBalancer` / `Ingress` / 커스텀 `Operator` / `Argo CD` / `Harbor` | **`Terraform`** | 플랫폼 기반을 구성하고 버전/설정을 고정 |
| `300 이후` | `Data Pipeline` 애플리케이션 | **`Helm`** | 애플리케이션을 패키징하고 지속적으로 배포/업데이트 |
| `argocd/` 에 등록된 차트 | 현재 `301-elasticsearch` · `301-hadoop` · `301-kafka` · `301-rustfs` · `301-neo4j` · `302-monitoring` · `303-postgres` · `304-airflow` · `304-airflow-rsync` · `305-api` · `306-cdc` · `307-pipeline` · `308-spark` | **`Argo CD`** + GitLab CD | `develop` merge 커밋을 그대로 클러스터에 반영 (이미지 태그 주입 · 롤링 완료 대기) |

---

### 왜 이렇게 나누는가?

`Storage`, `LoadBalancer`, `Ingress`, `Registry` 같은 기반 구성은 애플리케이션보다 변경 빈도가 낮기 때문에 `Terraform`으로 **버전과 설정을 코드로 고정하고 `plan → apply` 방식으로 관리**합니다.

반면 **애플리케이션은 운영 과정에서 변경이 계속 발생합니다.**
기능 수정, 이미지 업데이트, 설정 변경, 스케일 조정, 버전 업그레이드, 롤백 및 재배포 등이 반복되기 때문에 애플리케이션을 **`Helm Chart`로 패키징**하여 변경에 유연하게 대응할 수 있도록 구성합니다.

`ArgoCD`(`104-argocd`)는 `Git`(`develop`)에 반영된 `Helm` 차트를 클러스터에 동기화합니다. 자동 sync 는 끄고 **GitLab CD 가 검증을 마친 merge 커밋만 sync** 하도록 해, 배포 시점을 파이프라인이 통제합니다. 차트는 `argocd/` 에 `Application` 을 등록하는 순서로 하나씩 이관합니다 (→ 배포 실행 `104-argocd`).

---
</br>

# ✨ 주요 특징
- **역할별 도구 분리**
  - 플랫폼(100~200)은 Terraform
  - 애플리케이션 워크로드(300 이후)는 Helm 차트(+ ArgoCD)
- **스택 기반 모듈 구조** 
  - 번호 디렉토리 하나 = 독립 스택(Terraform 루트 모듈 또는 Helm 차트)
  - 번호가 → 적용 순서 입니다.

---
</br>


# 📋 프로젝트 환경
| 항목 | 내용 |
|------|------|
| OS | Ubuntu 24.04 |
| Ansible | OS 기본 설정 / K8s 클러스터 / 노드 선행작업 |
| Kubernetes | kubeadm 3노드 (ap=control-plane / s1=worker-node / s2=worker-node), `v1.34.4` (패키지 핀 `1.34.4-1.1`, hold) |
| Container Runtime | containerd `2.2.1-0ubuntu1~24.04.3` + runc `1.3.4-0ubuntu1~24.04.1` → 버전 hold (AppArmor DENIED 버그 수정 포함), sandbox `pause:3.10.1` |
| CNI | Cilium `1.20.1` → eBPF Native Routing + kube-proxy replacement + Hubble UI |
| Terraform | `1.15.8` → 플랫폼(100~200) 기본 구성 프로비저닝 |
| Helm | `3.19.0` → 데이터 레이어 워크로드 배포 |
| Argo CD | `v3.5.4` (차트 `argo-cd 10.10.1`) → GitOps 동기화, GitLab CD 가 sync 트리거 |
| Provider | kubernetes `2.38.0` / helm `3.2.0` / harbor `3.10.21` / time `0.14.2` |
| BuildKit | `0.32.2` → docker 없이 이미지 빌드/push, Harbor 연동 |


---
</br>

# 📂 디렉토리 구조
```bash
Infrastructure-as-Code-Terraform.kubernetes/
│
│ # ── 플랫폼 인프라 (Terraform) ────────────────────────────────
├── 100-base/               # Kubernetes 기본 스토리지 구성 (StorageClass, Longhorn)
├── 101-metallb/            # 온프렘 LoadBalancer 구성 (MetalLB)
├── 102-ingress/            # 외부 트래픽 진입점 구성 (VIP, ingress-nginx, PostgreSQL VIP)
├── 103-cnpg/               # PostgreSQL 운영을 위한 CloudNativePG Operator
├── 104-argocd/             # GitOps 동기화 (Argo CD + CD 전용 계정 gitlab-ci)
├── 200-harbor/             # 사설 컨테이너 이미지 레지스트리 (Harbor)
│
│ # ── 애플리케이션 플랫폼 (Helm, argocd/ 등록 차트는 ArgoCD) ────
├── 300-data-layer-base/    # 데이터 레이어 공통 리소스 (Namespace, ConfigMap, Secret, RBAC)
├── 301-elasticsearch/      # Elasticsearch 3노드 (hostNetwork + Local PV) ← ArgoCD 관리
├── 301-hadoop/             # HDFS HA (ZooKeeper, JournalNode, NameNode+ZKFC, DataNode) ← ArgoCD 관리
├── 301-kafka/              # Kafka(KRaft) 클러스터 및 운영 도구 (Schema Registry, UI, Exporter) ← ArgoCD 관리
├── 301-neo4j/              # 그래프 DB (Neo4j Community 단일 인스턴스 + Longhorn PVC) ← ArgoCD 관리
├── 301-rustfs/             # 내부 전용 S3 (RustFS 3노드 EC 2+1 + Local PV) ← ArgoCD 관리
├── 302-monitoring/         # 모니터링 스택 (Alloy, Prometheus, Grafana) ← ArgoCD 관리
├── 303-postgres/           # PostgreSQL 클러스터 구성 (CNPG, 2인스턴스) ← ArgoCD 관리
├── 304-airflow/            # 워크플로우 오케스트레이션 (Airflow) ← ArgoCD 관리
├── 304-airflow-rsync/      # Airflow 코드 디렉토리 노드 간 동기화 (rsync Sync Pod) ← ArgoCD 관리
├── 305-api/                # 데이터 레이어 API 및 관리 서비스 (FastAPI) ← ArgoCD 관리
├── 306-cdc/                # CDC 파이프라인 (Kafka Connect, Debezium) ← ArgoCD 관리
├── 307-pipeline/           # 데이터 처리 및 Consumer 파이프라인 ← ArgoCD 관리
├── 308-spark/              # Spark on K8s 작업 창구 (Iceberg) ← ArgoCD 관리
├── 400-test-rdb/           # CDC 연동 테스트용 RDB (Oracle, SQL Server, PostgreSQL, MySQL)
│
└── argocd/                 # ArgoCD Application (앱 1개 = 파일 1개, 현재 13개)
```

---
</br>

## 🏗️ Terraform 스택의 공통 파일 구성 (100 ~ 200 스택)

```bash
각 스택 내부(공통 파일 구성):
├── versions.tf             # Terraform 및 Provider 버전 고정
├── providers.tf            # Kubernetes Provider 설정
├── variables.tf            # 변수 정의 (설명 / 타입)
├── terraform.tfvars        # variables.tf 에서 정의한 변수 설정값 명시
├── secrets.auto.tfvars     # 비밀번호 등 민감 정보 (200-harbor 만)
└── <컴포넌트>.tf           # 컴포넌트별 Terraform 리소스

```
> **번호 디렉토리 하나가 독립된 `Terraform` 루트 모듈이며 각자 자기 `state`를 가집니다.**

> **설계 원칙**
>
> - **1개의 번호 디렉토리 = 1개의 독립적인 Terraform 프로젝트**
> - **1개의 `.tf` 파일 = 1개의 기능(컴포넌트)**
> - 스택 간 의존성은 **배포 순서(디렉토리 번호)** 로 관리합니다.

---
</br>

## ⎈ Helm 차트 스택의 공통 파일 구성 (300 이후)

```bash
각 차트 내부(공통 파일 구성):
├── Chart.yaml              # 차트 이름/버전 (정확 고정)
├── values.yaml             # 환경별 설정값
├── values.schema.json      # 필수 키/형식 검증 (누락/오타를 배포 전에 차단)
├── templates/*.yaml        # Kubernetes YAML 템플릿
└── templates/NOTES.txt     # 설치 후 안내 출력
```

---
</br>

# ⚙️ 0단계 → 이미지 빌드/푸시 (Terraform/Helm 밖 수동 단계)
> **`200-harbor` apply 직후, 워크로드 스택(`301~307`, `400`) 배포 전에 한 번 실행합니다.**
```bash
docker login data-layer-harbor:80           # 사전: /etc/docker/daemon.json 의 insecure-registries ["data-layer-harbor:80"] (docker 경로 — buildctl 경로는 Ansible buildkitd 롤이 인증 파일을 만든다)
/data_layer_project/data_pipeline/scripts/build_and_push.sh v0.1.0
```
- 모든 워크로드는 `data-layer-harbor:80/data-layer/<name>:<tag>` 를 pull 한다
- 여기서 쓴 태그를 `values.common.yaml` 의 `global.imageTag` 에 **그대로** 넣는다
  (예외: `argocd/` 등록 차트(`301-elasticsearch` · `301-hadoop` · `301-kafka` · `301-rustfs` · `301-neo4j` · `302-monitoring` · `303-postgres` · `304-airflow` · `304-airflow-rsync` · `305-api` · `306-cdc` · `307-pipeline` · `308-spark`)는 MR CI 가 소스 디렉토리 해시를 태그로 push 하고 CD 가 ArgoCD 파라미터로 넣는다 → `104-argocd` 'CD 흐름'. 303 은 태그 앞에 PG 버전 — CNPG 가 태그에서 PG 버전을 읽는다, 304 는 빌드 입력 3파일만 해시 — 폴더에 DAG 코드가 같이 있다, 305 는 Dockerfile 이 COPY 하는 입력만 해시 — 빌드 컨텍스트가 `data_pipeline` 전체다, 306 은 Dockerfile 하나만 해시 — 폴더에 커넥터 JSON 이 같이 있다, 307 은 이미지 6종마다 Dockerfile 이 COPY 하는 입력만 해시 — 공용 모듈을 나눠 쓴다)
- `[주의]` `imagePullPolicy: IfNotPresent` 라서 **태그 재사용 금지**

---
</br>

# 🚀 배포 실행
**번호 순서대로** 배포합니다. 
- 플랫폼(`100~200`)은 → `Terraform`
- 데이터 레이어 워크로드(`300 이후`)는 → `Helm`
- 그중 `argocd/` 에 등록된 차트(현재 `301-elasticsearch` · `301-hadoop` · `301-kafka` · `301-rustfs` · `301-neo4j` · `302-monitoring` · `303-postgres` · `304-airflow` · `304-airflow-rsync` · `305-api` · `306-cdc` · `307-pipeline` · `308-spark`)는 → `ArgoCD` (develop merge 후 GitLab CD 가 sync)

```bash
# Terraform 스택
terraform -chdir=<스택> fmt -check     # 포맷 검사
terraform -chdir=<스택> validate       # 문법 검증 (init 이후)


# Helm 차트 스택
helm lint <차트 디렉토리>                                    # 문법 + values.schema.json 

[검증]
helm template <릴리스> <차트 디렉토리> | kubectl diff -f -   # 배포 전 변경 미리보기
```

---
</br>

## 1️⃣ 플랫폼 → Terraform (100 ~ 200)

```bash
# 테라폼/Helm 프로젝트 디렉토리 이동
cd /data_layer_project/Infrastructure-as-Code-Terraform.kubernetes
```

---

### 🔹1. 100-base
- **Kubernetes 스토리지 `PV` 구성 (`StorageClass, Longhorn`) 프로비저닝**

```bash
1. 100-base 실행
terraform -chdir=100-base init    → Terraform 실행 환경 준비 / Provider 다운로드
terraform -chdir=100-base plan    → 무엇을 변경할지 미리 확인
terraform -chdir=100-base apply   → Kubernetes 스토리지 PV 구성 (StorageClass, Longhorn)

[검증]
1. 쿠버네티스 스토리지 클래스 확인
kubectl get sc → local-path = defaut / longhorn

2. 파드 기동 상태 확인
kubectl get pods -n local-path-storage → 파드 Running 확인
kubectl get pods -n longhorn-system → 파드 Running 확인

3. Longhorn이 노드 3대를 인식했는지
kubectl get nodes.longhorn.io -n longhorn-system → READY 컬럼 = True
```

---

### 🔹2. 101-metallb
- **온프레미스 `LoadBalancer` 구현체(`MetalLB`) 프로비저닝**
  - 온프레미스 환경에서 `type: LoadBalancer Service`가 `<pending>` 상태에 머무르는 문제를 해결하기 위해 `VIP` 할당 및 `L2(ARP)` 광고 기능을 제공
  - **이 스택은 `MetalLB`의 `Controller`와 `Speaker`만 설치하며**, VIP 대역(IPAddressPool)과 광고 정책(L2Advertisement)은 102-ingress 스택에서 관리

```bash
1. 101-metallb 실행
terraform -chdir=101-metallb init    → Terraform 실행 환경 준비 / Provider 다운로드
terraform -chdir=101-metallb plan    → 무엇을 변경할지 미리 확인
terraform -chdir=101-metallb apply   → MetalLB 구현체 구성

[검증]
# 1. MetalLB Pod가 정상적으로 실행 중인지 확인
kubectl get pods -n metallb-system

# 2. MetalLB가 사용하는 CRD가 Kubernetes에 등록되었는지 확인
kubectl get crd | grep metallb

# 3. BGP 관련 frr-k8s가 실행되지 않는지 확인
kubectl get ds -n metallb-system
```

---

### 🔹3. 102-ingress

- **클러스터 외부 진입점(VIP) 구성**
  - MetalLB `IPAddressPool` + `L2Advertisement`로 VIP 2개 할당
  - `ingress-vip` → `ingress-nginx`를 통한 **HTTP(L7) 단일 진입점**
  - `postgres-vip` → `303-postgres-external` Service를 통한 **PostgreSQL TCP(L4) 전용 진입점**

- **VIP 후보 = LAN 노드 라벨**
  - `lan_nodes`(지금 `["ap"]`)마다 `data-layer.io/lan=true` 라벨 → `L2Advertisement` 와 `ingress-nginx` 가 같은 라벨로 노드를 고른다
  - 광고(ARP 응답)는 라벨 붙은 노드의 `lan_interface`(eth0)에서만 → s1·s2 는 ap 위 VM 이라 LAN NIC 가 없어 후보가 아니다(dev 는 VIP 넘김 없음)

- **ingress-nginx 배치**
  - LAN 노드에만 뜬다(`replicaCount` = `ingress_replicas` 1)
  - `externalTrafficPolicy: Local`로 **클라이언트 원본 IP 보존**
  - MetalLB는 LAN 노드 중 `ingress-nginx` Pod가 실행 중인 노드에서만 VIP 광고
  - 운영에서 LAN 노드를 늘리면 `ingress_replicas` ≥ 2 + 노드 분산(anti-affinity) — 파드가 한 노드에 몰리면 .240 이 넘어갈 곳이 없다

- **Ingress 리소스 관리**
  - 이 스택에서는 **Ingress Controller만 설치**
  - 실제 `Ingress` 리소스는 **각 애플리케이션 스택에서 관리**

```bash
1. 102-ingress 실행
terraform -chdir=102-ingress init    → Terraform 실행 환경 준비 / Provider(helm, kubernetes) 다운로드
terraform -chdir=102-ingress plan    → 무엇을 변경할지 미리 확인
terraform -chdir=102-ingress apply   → VIP 등록 + ingress-nginx 구성

[검증]
# 1. VIP 풀/광고 정책이 등록되었는지 확인 (ingress-vip, postgres-vip)
kubectl get ipaddresspool,l2advertisement -n metallb-system

# 2. ingress-nginx Service가 VIP를 받았는지 확인 (EXTERNAL-IP = ingress_vip, <pending> 아님)
kubectl get svc -n ingress-nginx ingress-nginx-controller

# 3. LAN 노드 라벨과 컨트롤러 파드 위치 확인 (파드는 라벨 붙은 노드에만)
kubectl get nodes -L data-layer.io/lan
kubectl get pods -n ingress-nginx -o wide

# 4. VIP를 광고 중인 노드가 컨트롤러 파드가 있는 노드인지 확인 (externalTrafficPolicy: Local)
kubectl describe svc -n ingress-nginx ingress-nginx-controller | grep nodeAssigned

# 5. 외부에서 VIP로 실제 응답 확인 → 404 Not Found면 정상 (Ingress 규칙이 아직 없을 뿐, nginx까지 도달)
curl -i http://<ingress_vip>/
```

---

### 🔹4. 103-cnpg

- **CloudNativePG(CNPG) Operator + CRD 설치**
  - Kubernetes에서 PostgreSQL의 **초기화/복제/Failover**를 자동 관리
  - `Cluster`, `Database`, `Pooler` 등의 **CNPG CRD 등록**

- **PostgreSQL 클러스터는 이 스택에서 생성하지 않음**
  - `103-cnpg` → Operator + CRD 설치
  - `303-postgres` → `Cluster` CR 생성 → PostgreSQL 클러스터 운영
  - 따라서 **103-cnpg가 먼저 설치되어야 303-postgres의 `Cluster` CR 생성 가능**

- **Operator 이미지는 차트 기본 이미지(`ghcr.io`) 사용**
  - 폐쇄망 환경에서는 외부 Registry 접근이 불가하므로
    **노드 3대에 이미지 사전 Pull 필요**
  - `crictl pull`로 이미지 선반입

```bash
1. 103-cnpg 실행
terraform -chdir=103-cnpg init    → Terraform 실행 환경 준비 / Provider 다운로드
terraform -chdir=103-cnpg plan    → 무엇을 변경할지 미리 확인
terraform -chdir=103-cnpg apply   → CNPG 오퍼레이터 + CRD 구성

[검증]
# 1. CNPG 오퍼레이터 Pod가 정상적으로 실행 중인지 확인
kubectl get pods -n cnpg-system

# 2. CNPG CRD(Cluster, Database, Pooler 등)가 Kubernetes에 등록되었는지 확인
kubectl get crd | grep cnpg.io
```

---

### 🔹5. 104-argocd

- **Argo CD 설치 → 워크로드 차트를 `develop` 커밋 기준으로 클러스터에 동기화**
  - 이 스택은 **설치까지만** → 배포 단위(`Application`)는 `argocd/<앱>.yaml` 에서 앱마다 관리
  - **자동 sync 없음** → develop merge 후 **GitLab CD 잡이 sync 를 트리거** (검증을 통과한 커밋만 나간다)
  - **이미지 태그는 Git 에 없다** → CD 가 앱 파라미터로 주입 (`argocd app set --helm-set-string imageTag=<해시>` — 이미지가 4종인 kafka 는 `imageTags.*` 4개를 한 번에, postgres 는 `<PG 버전>-<해시>`, airflow 는 빌드 입력 3파일 해시)
- **구성**
  - UI → Ingress `http://data-layer-argocd` (차트가 Ingress 생성, `server.insecure` — 클러스터 전체 HTTP)
  - Dex · Notifications 끔 → SSO 없음, 알림은 GitLab alert 잡 담당 (노드 메모리 절약)
  - CD 전용 계정 `gitlab-ci` → `apiKey` 만 (UI 로그인 불가), 권한 `get` · `sync` · `update`(파라미터 주입) — `delete` 없음
  - `terraform apply` 가 실행 머신에 **서버와 같은 버전의 `argocd` CLI** 를 설치 (차트 버전이 바뀔 때만 재설치)

```text
[CD 흐름]  .gitlab/scripts/argocd-deploy.sh

feature → MR(develop)
  CI  : helm lint/template → 이미지 빌드 → Harbor push  <name>:<디렉토리 해시 12자리>   (이미 있으면 생략)
merge → develop
  CD  : 사전 상태 확인 (ES = green / HDFS = hdfs-green.sh / Kafka = kafka-green.sh / RustFS = rustfs-green.sh / Neo4j·Monitoring·Postgres·Airflow·Airflow rsync = 없음)
        → Harbor 에 <해시> 태그 존재 확인              (없으면 중단 — 이미지가 여럿이면 전부)
        → argocd app set  <앱> --helm-set-string imageTag=<해시>   (kafka = imageTags.* 4개 · monitoring = 3개 · postgres = <PG 버전>-<해시> · airflow = 3파일 해시)
        → argocd app sync <앱> --revision <merge SHA>   (develop 이 앞서가도 검증한 커밋만)
        → argocd app wait <앱> --health                 (STS 롤링 완료까지 · Neo4j 는 readiness 의 첫 쿼리 성공까지 · Monitoring 은 Alloy 까지 — DaemonSet 은 막히면 타임아웃 · Postgres 는 Cluster phase · Airflow rsync 는 전 노드 첫 동기화까지)
        → 사후 상태 확인 (HDFS = hdfs-green.sh / Kafka = kafka-green.sh / RustFS = rustfs-green.sh / Postgres = postgres-green.sh — 파드 이미지·Ready·phase / Neo4j·Monitoring·Airflow·Airflow rsync = 없음 — wait 가 곧 확인)
```

| Application | 차트 | 이미지 소스 (태그 = 디렉토리 해시) | CD 잡 |
|---|---|---|---|
| `elasticsearch` | `301-elasticsearch` | `data_pipeline/data_layer_elasticsearch` | `.gitlab/cd/elasticsearch.yml` |
| `hadoop` | `301-hadoop` | `data_pipeline/data_layer_hadoop` | `.gitlab/cd/hadoop.yml` |
| `kafka` | `301-kafka` | `data_pipeline/data_layer_kafka{,_schema_registry,_ui,_exporter}` (4종 — 표는 `.gitlab/ci/kafka.yml` 의 `.kafka:images`) | `.gitlab/cd/kafka.yml` |
| `rustfs` | `301-rustfs` | `data_pipeline/data_layer_rustfs` (RustFS 1.0.3 + `mc`) | `.gitlab/cd/rustfs.yml` |
| `neo4j` | `301-neo4j` | `data_pipeline/data_layer_neo4j` (`neo4j:5.26.30-community` FROM 한 줄) | `.gitlab/cd/neo4j.yml` |
| `monitoring` | `302-monitoring` | `data_pipeline/data_layer_{alloy,prometheus,grafana,statsd_exporter}` (4종 — 표는 `.gitlab/ci/monitoring.yml` 의 `.monitoring:images`) | `.gitlab/cd/monitoring.yml` |
| `postgres` | `303-postgres` | `data_pipeline/data_layer_postgres` (태그 = `<PG 버전>-<해시>` — `.gitlab/scripts/postgres-tag.sh`, 이미지 정보는 `.gitlab/ci/postgres.yml` 의 `.postgres:image`) | `.gitlab/cd/postgres.yml` |
| `airflow` | `304-airflow` | `data_pipeline/data_layer_airflow` 의 빌드 입력 3파일(태그 = `Dockerfile`·`Dockerfile.dockerignore`·`requirements.txt` 해시 — `.gitlab/scripts/airflow-tag.sh`, 이미지 정보는 `.gitlab/ci/airflow.yml` 의 `.airflow:image`) | `.gitlab/cd/airflow.yml` |
| `airflow-rsync` | `304-airflow-rsync` | `data_pipeline/data_layer_rsync` (`alpine:3.24.1` + rsync·openssh-client·inotify-tools — Harbor 이름은 `rsync`, 앱 이름과 다르다) | `.gitlab/cd/airflow-rsync.yml` |
| `api` | `305-api` | `data_pipeline` 의 빌드 입력(태그 = Dockerfile 이 COPY 하는 입력 + `.dockerignore` 해시 — `.gitlab/scripts/api-tag.sh`, 빌드 컨텍스트 `data_pipeline` = `APP_BUILD_CONTEXT`, 이미지 정보는 `.gitlab/ci/api.yml` 의 `.api:image`) | `.gitlab/cd/api.yml` |
| `cdc` | `306-cdc` | `data_pipeline/data_layer_debezium/Dockerfile` (`quay.io/debezium/connect:3.5.2.Final` — 태그 = Dockerfile 하나의 해시 `.gitlab/scripts/cdc-tag.sh`, 같은 폴더의 커넥터 JSON 은 해시에 없다, Harbor 이름은 `kafka-connect` — 앱 이름과 다르다, 이미지 정보는 `.gitlab/ci/cdc.yml` 의 `.cdc:image`) | `.gitlab/cd/cdc.yml` |
| `pipeline` | `307-pipeline` | `data_pipeline` 의 이미지 6종(cdm-mapper · cdm-consumer-rdb/graph/warehouse · cdm-lineage-consumer · tcp-socket-collector — 태그 = 이미지마다 Dockerfile 이 COPY 하는 입력 + `.dockerignore` 해시 `.gitlab/scripts/pipeline-tag.sh`, 빌드 컨텍스트 `data_pipeline` = `APP_BUILD_CONTEXT`, 표는 `.gitlab/ci/pipeline.yml` 의 `.pipeline:images` → 파라미터 `imageTags.<이미지 이름>` 6개) | `.gitlab/cd/pipeline.yml` |
| `spark` | `308-spark` | `data_pipeline/data_layer_spark` (`apache/spark:3.5.9` + Iceberg 런타임·PostgreSQL JDBC jar — workbench 와 executor 가 같은 이미지) | `.gitlab/cd/spark.yml` |

> 태그 = 소스 디렉토리 해시 → **내용이 같으면 태그도 같다** → 재빌드도, 롤링도 일어나지 않는다. `resource_group` 으로 같은 앱의 배포는 한 번에 하나.
> sync 타임아웃 = `ARGOCD_WAIT_TIMEOUT` → helm hook 은 Argo 에서 PostSync 훅이 되어 모든 리소스 Healthy 뒤에 돈다 → 훅이 있는 앱(`301-hadoop` 의 `hadoop-dirs` · `301-kafka` 의 `kafka-topics` · `301-rustfs` 의 `rustfs-buckets`)은 sync 가 롤링 전체를 기다린다.

```bash
1. 104-argocd 실행
terraform -chdir=104-argocd init    → Provider(helm, time) 다운로드
terraform -chdir=104-argocd plan    → 무엇을 변경할지 미리 확인
terraform -chdir=104-argocd apply   → Argo CD 설치 + argocd CLI(/usr/local/bin) 설치

2. GitLab CD 토큰 발급 (1회)
argocd login data-layer-argocd --plaintext --grpc-web --username admin
argocd account generate-token --account gitlab-ci
→ GitLab CI/CD Variables 에 ARGOCD_AUTH_TOKEN (Masked) 로 등록
   (서버 주소·옵션은 .gitlab-ci.yml 의 ARGOCD_SERVER / ARGOCD_OPTS)

3. Application 등록 (앱마다 1회)
kubectl apply -f argocd/elasticsearch.yaml
kubectl apply -f argocd/hadoop.yaml
kubectl apply -f argocd/kafka.yaml
kubectl apply -f argocd/rustfs.yaml
kubectl apply -f argocd/neo4j.yaml
kubectl apply -f argocd/monitoring.yaml
kubectl apply -f argocd/postgres.yaml
kubectl apply -f argocd/airflow.yaml
kubectl apply -f argocd/airflow-rsync.yaml
kubectl apply -f argocd/api.yaml
kubectl apply -f argocd/cdc.yaml
kubectl apply -f argocd/pipeline.yaml
kubectl apply -f argocd/spark.yaml
→ imageTag 가 없어 첫 렌더는 실패(ComparisonError)가 정상 → 첫 CD 잡이 넣는다
→ CD 잡이 앱을 찾아야 하므로 그 차트의 첫 MR 을 merge 하기 **전에** 등록한다
→ 클러스터에 아직 없는 앱(kafka · rustfs 처음)은 CD 의 사전 상태 확인이 실패한다 → 첫 설치만 MR 단계에서 손으로 1회 (301-kafka/README.md '첫 설치')
→ 사전 확인이 없는 neo4j·monitoring·postgres·airflow·airflow-rsync·api·cdc·pipeline·spark 는 등록만 돼 있으면 merge CD 가 설치까지 하지만, 첫 기동 문제를 merge 전에 보려고 같은 절차로 손으로 설치했다

[검증]
# 1. 컴포넌트 Running (server / repo-server / application-controller / applicationset-controller / redis)
kubectl get pods -n argocd

# 2. UI 응답 (200)
curl -sI http://data-layer-argocd | head -1

# 3. 앱 상태 = Synced / Healthy, 주입된 imageTag 확인
argocd app get elasticsearch --show-params
argocd app get hadoop --show-params
argocd app get kafka --show-params
argocd app get rustfs --show-params
argocd app get neo4j --show-params
argocd app get monitoring --show-params
argocd app get postgres --show-params
argocd app get airflow --show-params
argocd app get airflow-rsync --show-params
argocd app get api --show-params
argocd app get cdc --show-params
argocd app get pipeline --show-params
argocd app get spark --show-params
```

- `[주의]` **`argocd/*.yaml` 을 다시 `kubectl apply` 해도 CD 가 넣은 파라미터는 남는다** (파일에 없는 필드는 안 건드림) → 지워지는 건 앱을 지웠다 다시 만들거나 `kubectl replace` 할 때 → 렌더 실패 → 해당 앱의 최근 deploy 잡 **Retry** 로 복구
- `[주의]` **Argo CD 가 관리하는 차트는 `helm install/upgrade` 를 섞지 않는다** → 수동 배포는 `argocd app set` / `argocd app sync`
- `[주의]` **helm 으로 운영하던 차트를 넘길 때는 먼저 `helm upgrade` 로 라이브를 최신 차트에 맞춘다** → 라이브에 helm 이 넣은 필드의 종류가 바뀌면(probe `tcpSocket` → `exec` 등) Argo(kubectl apply)가 옛 필드를 못 지워 `may not specify more than 1 handler type` 으로 첫 sync 가 실패한다. `helm template ... | kubectl diff -f -` 가 이미지 줄만 바꾸면 넘겨도 된다
- 차트 버전 변경 → CI 이미지 `.gitlab/image_dir/gitlab_cicd/Dockerfile` 의 `ARGOCD_VERSION` 과 **같은 커밋** (CLI ↔ 서버 버전 일치)
- admin 비밀번호 → `terraform.tfvars` 에 **bcrypt 해시**(`argocd account bcrypt --password <비번>`)로 교체 후 apply
- Argo CD 이미지는 차트 기본 레지스트리(외부) → Harbor 대상이 아니다 (`103-cnpg` 와 같음)

---

### 🔹6. 200-harbor
- **컨테이너 이미지 레지스트리(`Harbor`) 프로비저닝**
  - 전 스택의 이미지 저장소로 사용하며, HTTP 레지스트리이므로 각 노드의 `containerd`에 `insecure-registry` 설정이 필요하다.
  - Harbor의 `Service`와 `Ingress`를 함께 생성하고, 대용량 이미지 `Push`를 위해 Ingress의 업로드 용량/버퍼링/타임아웃/HTTPS 리다이렉트를 설정한다.
  - Harbor 컴포넌트 7종과 PVC 5종을 `harbor_node_name`에 고정 배치한다.
  - `local-path PV`가 노드에 종속되므로 배치 노드 변경 시 재설치가 필요하다.
  - 이미지 백업 → RustFS `harbor-backup` 버킷의 tar(`data_pipeline/scripts/harbor_backup.sh`) — Harbor 는 한 노드뿐이라 그 노드를 잃어도 되돌릴 수 있게

```bash
1. 200-harbor 실행
terraform -chdir=200-harbor init    → Terraform 실행 환경 준비 / Provider 다운로드 (helm · harbor)
terraform -chdir=200-harbor plan    → 무엇을 변경할지 미리 확인
terraform -chdir=200-harbor apply   → Harbor 설치 + data-layer 프로젝트 생성

[검증]
# 1. 컴포넌트 7종이 모두 Running 이며 지정한 단일 노드에 배치되었는지 확인
kubectl get pods -n harbor -o wide

# 2. PVC 5종이 모두 Bound 이며 StorageClass 가 local-path 인지 확인
kubectl get pvc -n harbor

# 3. Ingress 가 생성되고 Push 용 어노테이션 4종이 적용되었는지 확인
kubectl describe ingress -n harbor harbor-ingress | grep -A10 Annotations

# 4. 레지스트리 API 응답 확인 (200 또는 401 이면 정상)
curl -sI http://data-layer-harbor/v2/ | head -1

# 5. Core Probe 완화 패치가 반영되었는지 확인 (timeoutSeconds=5)
kubectl get deploy -n harbor harbor-core \
  -o jsonpath='{.spec.template.spec.containers[0].livenessProbe.timeoutSeconds}{"\n"}'

[운영] 이미지 백업 → RustFS harbor-backup 버킷 (301-rustfs 배포 뒤 · ap 에서 · 저장소 루트 /data_layer_project 기준)
sh data_pipeline/scripts/harbor_backup.sh backup     # 지금 파드가 쓰는 Harbor 이미지 → <이름>/<태그>.tar (있으면 건너뜀)
sh data_pipeline/scripts/harbor_backup.sh list
HARBOR_PASSWORD=<harbor_admin_password> sh data_pipeline/scripts/harbor_backup.sh restore   # 재설치 뒤 복원 (→ 301-rustfs/README.md 'Harbor 이미지 백업')
```

---
</br>

## 2️⃣ 워크로드 → Helm 차트 (300 이후 ~)

```bash
# 테라폼/Helm 프로젝트 디렉토리 이동
cd /data_layer_project/Infrastructure-as-Code-Terraform.kubernetes
```

---

### 🔹1. 300-data-layer-base
- **data-layer 워크로드 공용 오브젝트 프로비저닝**
  (`Namespace` 1 / `ConfigMap` 1 / `Secret` 2 / `ClusterRoleBinding` 1)
- **값의 원본은 전부 `values.common.yaml`** → ConfigMap `data-layer-env` 78키 = `global.env` 59키(키 이름 그대로) + 접속 주소 19키(템플릿이 `global` 원본에서 조립), Secret = `global.secrets`
- **값 변경 = `values.common.yaml` 수정 → `helm upgrade` → 읽는 워크로드 재기동(사람이)** → 다른 릴리스라 `checksum` 자동 롤아웃이 없다 (아래 '값 변경')

```bash
# =====================================================
# 300-data-layer-base 배포
# =====================================================

# global.* 값 주입 + Helm 문법/스키마 검증
helm lint 300-data-layer-base -f values.common.yaml -f values.common.secret.yaml

# 렌더링 결과 확인
helm template data-layer-base 300-data-layer-base -f values.common.yaml -f values.common.secret.yaml


# 생성 오브젝트 수 확인
# Namespace 1 / Secret 2 / ConfigMap 1 / ClusterRoleBinding 1
# Secret 사이 `---` 누락 여부 확인
helm template data-layer-base 300-data-layer-base -f values.common.yaml -f values.common.secret.yaml \
  | kubectl apply --dry-run=client -f - -o name


# Helm Release는 default namespace에 관리
# data-layer Namespace는 차트가 직접 생성
helm install data-layer-base ./300-data-layer-base \
  -f values.common.yaml -f values.common.secret.yaml \
  -n default


# =====================================================
# 검증
# =====================================================

# 1. Helm Release 상태
helm -n default ls
# → STATUS = deployed


# 2. Namespace 생성 확인
kubectl get ns data-layer
# → STATUS = Active


# 3. 공용 ConfigMap / Secret 확인
kubectl -n data-layer get \
  cm/data-layer-env \
  secret/data-layer-secrets \
  secret/data-layer-postgres-app-user
# → DATA = 63 / 8 / 2

# Base Chart 소유 리소스 확인
kubectl -n data-layer get cm,secret
# → ConfigMap 1개 + Secret 2개
# → kube-root-ca.crt는 Kubernetes 자동 생성


# 서비스별 ConfigMap은 각 차트에서 관리
# → 301 Kafka
# → 302 Monitoring
# → 307 Pipeline


# 중복 Secret 키가 없는지 확인
# RustFS / PostgreSQL 계정은 원본 Secret을 직접 참조
kubectl -n data-layer get secret data-layer-secrets \
  -o go-template='{{range $k,$v := .data}}{{$k}}{{"\n"}}{{end}}' \
  | grep -cE 'RUSTFS_|COLLECTOR_DB'
# → 0


# 중복 ConfigMap 키가 없는지 확인
# 서비스별 환경변수 이름은 configMapKeyRef로 변환
kubectl -n data-layer get cm data-layer-env \
  -o go-template='{{range $k,$v := .data}}{{$k}}{{"\n"}}{{end}}' \
  | grep -cE 'LINEAGE_PG_DSN|TCP_SOCKET_PG_DSN|TCP_SOCKET_DLQ_TOPIC|GF_SERVER_ROOT_URL'
# → 0


# 4. 파생 접속값 확인
# values가 아닌 _helpers.tpl에서 생성
kubectl -n data-layer get cm data-layer-env \
  -o jsonpath='{.data.KAFKA_BOOTSTRAP}'
# → Kafka Broker Node IP

kubectl -n data-layer get cm data-layer-env \
  -o jsonpath='{.data.COLLECTOR_DB_HOST}'
# → 303 PostgreSQL CNPG RW Service

kubectl -n data-layer get cm data-layer-env \
  -o jsonpath='{.data.CDM_OBJSTORE_ENDPOINT}'
# → 301 RustFS Service


# 5. PostgreSQL App User Secret 타입 확인
# CNPG Role 생성과 API가 동일한 Secret을 사용
kubectl -n data-layer get secret \
  -o custom-columns=NAME:.metadata.name,TYPE:.type
# → data-layer-secrets = Opaque
# → data-layer-postgres-app-user = kubernetes.io/basic-auth


# 6. ClusterRoleBinding 확인
kubectl get clusterrolebinding data-layer-default-admin
# → data-layer:default ServiceAccount → cluster-admin


# 7. Helm 렌더링 결과와 클러스터 상태 비교
# 출력 없음 + exit 0 = 동일
helm template data-layer-base 300-data-layer-base \
  -f values.common.yaml -f values.common.secret.yaml \
  | kubectl diff -f -


# =====================================================
# 값 변경 (예: global.env 의 TCP_SOCKET_MAX_CONN)
# =====================================================

# 1. values.common.yaml → global.env 수정
# → 값은 따옴표 문자열 ("64") — 숫자로 두면 스키마가 막는다
# → 새 키도 여기 한 줄 (템플릿 수정 없음, 필수로 고정하려면 300 values.schema.json 의 env.required 에도)

# 2. 스키마 검증 + 라이브와 대조 → 바꾼 키만 diff 에 나와야 한다
helm lint 300-data-layer-base -f values.common.yaml -f values.common.secret.yaml
helm template data-layer-base 300-data-layer-base \
  -f values.common.yaml -f values.common.secret.yaml \
  | kubectl diff -f -

# 3. 반영 → ConfigMap 만 바뀐다
helm upgrade data-layer-base ./300-data-layer-base \
  -f values.common.yaml -f values.common.secret.yaml \
  -n default

# 4. 읽는 워크로드 재기동 (envFrom 은 파드 시작 때만 읽는다)
kubectl -n data-layer rollout restart deploy/<워크로드>
```

---

### 🔹2. 301-hadoop
- **HDFS HA (NameNode 2 + ZKFC, JournalNode 3, ZooKeeper 3, DataNode 3) → hostNetwork + 정적 Local PV**
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **RollingUpdate → ZooKeeper → JournalNode → NameNode → DataNode 순으로 한 대씩, readiness 가 게이트** (→ `301-hadoop/README.md` '롤링')

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 노드 로컬 디렉터리 준비 (Local PV)
# Ansible hadoop_prereq 롤로 사전 생성
# 미생성 노드는 Local PV 마운트 실패로 Pod 기동 불가
- bin/start_hadoop_prereq.sh <ansible_dir> all
- 디렉터리: /data/hadoop-{zookeeper,journalnode,namenode,datanode}

# hostNetwork 포트 사전 확인 (노드별 중복 불가)
- NameNode: 8020/9870
- JournalNode: 8485/8480
- ZKFC: 8019
- DataNode: 9866/9867/9864
- ZooKeeper: 2181/2888/3888/7000
ss -lnt | grep -E ':(8020|9870|8485|8480|8019|986[467]|2181|2888|3888|7000)$'   # 빈 출력

# Hadoop 이미지 (Hadoop 3.4.3 + ZooKeeper 3.9.5 / UID 1000)
# → MR CI 가 data_layer_hadoop 디렉토리 해시(12자리)를 태그로 빌드/Push
# → global.imageTag 를 쓰지 않는다 (imageTag 는 ArgoCD 앱 파라미터)

# data-layer 기본 리소스 선행 배포
- 300-data-layer-base 선행 배포
- 노드/포트/nameservice: values.common.yaml의 global 설정 사용
- Service 없음 (hostNetwork → 노드 IP 직접 사용)

# 104-argocd 설치 + argocd/hadoop.yaml 등록


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 템플릿 required → 해시를 직접 넣는다 (스키마가 없어 --set-string 필수)
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_hadoop)
helm lint 301-hadoop -f values.common.yaml --set-string imageTag=$HASH

# 렌더링 확인
helm template hadoop 301-hadoop -f values.common.yaml --set-string imageTag=$HASH

# 배포 = develop merge → CD 잡 (hdfs-green.sh → app set → sync → wait → hdfs-green.sh)
# 수동이 필요하면 → CD 잡과 같은 3단계
argocd app set  hadoop --helm-set-string imageTag=$HASH
argocd app sync hadoop
argocd app wait hadoop --health

# 최초 기동 시 HA 초기화 자동 수행 (약 2~3분)
# ZooKeeper → JournalNode → NameNode format/bootstrap → ZKFC → DataNode
# nn1의 bootstrapStandby retry/error는 nn0 기동 대기 중 발생하는 정상 로그
# 재기동 시 기존 fsimage가 있으면 format/bootstrap 생략
# hadoop-dirs (PostSync 훅) → STS 전부 Healthy 뒤 /warehouse 생성


# =====================================================
# 2. 배포 상태 확인
# =====================================================

# ArgoCD 는 helm template 으로 렌더해 적용한다 → helm ls / status 는 배포 상태를 반영하지 않는다
argocd app get hadoop --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = 배포한 해시

# HDFS 전체 상태 (CD 잡과 같은 스크립트)
CI_PROJECT_DIR=.. HDFS_EXPECTED_DN=3 HDFS_GREEN_RETRIES=1 sh ../.gitlab/scripts/hdfs-green.sh

→ [hdfs] GREEN — zookeeper leader=1 follower=2 / active=... standby=1 / datanode=3


# =====================================================
# 3. Pod / PVC / PV 확인
# =====================================================
kubectl -n data-layer get pod -l app.kubernetes.io/name=hadoop -o wide

# 11개 Running / Restart 0
# NameNode는 2/2 (NameNode + ZKFC)
# Pod IP = 노드 IP (hostNetwork)
# ordinal과 nodeNames 순서로 노드 고정

kubectl -n data-layer get pvc -l app.kubernetes.io/name=hadoop
kubectl get pv -l app.kubernetes.io/name=hadoop

# PVC 11개 Bound
# Local PV + claimRef로 Pod와 노드/디스크 고정


# =====================================================
# 4. HA 구성 확인
# =====================================================
# NameNode Active / Standby
kubectl -n data-layer exec hadoop-namenode-0 -c namenode -- hdfs haadmin -getAllServiceState

# Active 1대 / Standby 1대
# ZooKeeper 쿼럼
for i in 0 1 2; do kubectl -n data-layer exec hadoop-zookeeper-$i -- \
  bash -c 'exec 3<>/dev/tcp/127.0.0.1/2181; echo srvr >&3; grep -E "Mode|Zxid" <&3'; done

# Leader 1대 + Follower 2대
# Zxid 동기화 확인


# JournalNode EditLog 동기화
for ip in 192.168.56.38 192.168.56.39 192.168.56.40; do
  curl -s "http://$ip:8480/jmx?qry=Hadoop:service=JournalNode,name=Journal-datalayer" \
    | grep -oE '"(LastWrittenTxId|CurrentLagTxns)" ?: ?[0-9]+'
done

# 3대 LastWrittenTxId 동일 / CurrentLagTxns = 0


# DataNode / 블록 상태
kubectl -n data-layer exec hadoop-namenode-0 -c namenode -- hdfs dfsadmin -report \
  | grep -E 'Live datanodes|Dead datanodes|Under replicated|Missing blocks'

# Live 3 / Dead 0 / Under replicated 0 / Missing 0


# =====================================================
# 5. HDFS 쓰기 / 읽기 검증
# =====================================================
kubectl -n data-layer exec hadoop-namenode-0 -c namenode -- bash -c \
  'echo ok > /tmp/t && hdfs dfs -mkdir -p /smoke && hdfs dfs -put -f /tmp/t /smoke/t \
   && hdfs dfs -cat /smoke/t && hdfs fsck /smoke/t | grep -E "Status|Average block replication"'

# ok 출력
# Status: HEALTHY
# Average block replication: 3.0

kubectl -n data-layer exec hadoop-namenode-0 -c namenode -- hdfs dfs -rm -r -skipTrash /smoke

# 접속 정보
# fs.defaultFS = hdfs://datalayer
# 클라이언트는 nn0/nn1 주소가 포함된 hdfs-site.xml 필요
# Web UI: http://192.168.56.38:9870 / http://192.168.56.39:9870
# HDFS 슈퍼유저: hadoop
# 사용자 디렉터리는 /user/<계정> 생성 후 chown 필요


# =====================================================
# 6. NameNode 자동 페일오버 검증
# =====================================================
# Active 삭제 → preStop 이 Standby 로 넘기고 내려간다 (ZKFC 경유)
# 기존 Local PV를 사용하므로 데이터/포맷 상태 유지
kubectl -n data-layer delete pod hadoop-namenode-0

kubectl -n data-layer exec hadoop-namenode-1 -c namenode -- \
  hdfs haadmin -getAllServiceState

# s1:8020 active / ap:8020 standby


# 노드 장애 시
# Local PV 특성상 다른 노드로 Pod 이동하지 않음
# NameNode 1대가 서비스 유지
# DataNode는 replication=3으로 데이터 보호
# 노드 복구 후 기존 디스크에서 Pod 재기동


# =====================================================
# 7. 운영
# =====================================================
# 설정·이미지 변경 → MR → develop merge → CD 가 RollingUpdate
# sync-wave 순서 ZooKeeper(0) → JournalNode(1) → NameNode(2) → DataNode(3), STS 안에서는 큰 번호부터 한 대씩
# 다음 파드로 넘어가는 기준 = readinessProbe (JN 동기화 · NN HA/세이프모드 · DN 블록 복제)

# 롤링 관찰 → hadoop-namenode-* 에 Error / RESTARTS 증가가 없어야 정상
kubectl -n data-layer get pods -l app.kubernetes.io/name=hadoop -w

# 메모리: 현재 requests 미설정(BestEffort)
# 메모리 부족 시 values.yaml의 JVM heap부터 조정
ssh root@ap free -m

# [주의] helm install/upgrade/uninstall 금지
# → 이관 전 helm 릴리스 기록이 남아 있어 helm uninstall 은 Argo 가 관리하는 오브젝트까지 지운다
# 삭제 시 PV·StorageClass 는 남는다 (Delete=false), PVC 도 남는다 → 재설치 전 PVC 삭제
# 완전 초기화 시 모든 노드의 /data/hadoop-* 데이터 삭제
kubectl -n data-layer delete pvc -l app.kubernetes.io/name=hadoop
```

---

### 🔹3. 301-kafka
- **Kafka(KRaft) 3-Broker + 운영 도구 3종 → hostNetwork + 정적 Local PV**
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **RollingUpdate → kafka-2 → 1 → 0 한 대씩, readiness = 클러스터 URP 0 + 쿼럼 Lag ≤ 5 가 게이트** · sync-wave 브로커(0) → schema-registry·exporter(1) → kafka-ui(2) → 토픽 Job(PostSync) (→ `301-kafka/README.md` '롤링 재기동')

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 브로커 노드 디스크 사전 생성
     - Ansible kafka_prereq 실행 → 각 노드에 디렉토리 생성
     - /data/kafka-broker
     - /data/kafka-controller
     - 권한: root:root 2770

# 2. hostNetwork 포트 확인
     - 9092 / 9093 / 9094 / 9404 는 노드에서 사용 중이면 안 됨

# 3. Harbor 이미지 (kafka / schema-registry / kafka-ui / kafka-exporter)
     - MR CI 가 data_pipeline/data_layer_kafka* 디렉토리 해시(12자리)를 태그로 빌드/Push
     - global.imageTag 를 쓰지 않는다 (imageTags.* 는 ArgoCD 앱 파라미터)

# 4. 300-data-layer-base 선행 배포
     - 공용 ConfigMap data-layer-env (KAFKA_BOOTSTRAP · SCHEMA_REGISTRY_URL …) / Secret

# 5. 104-argocd 설치 + argocd/kafka.yaml 등록
     - 클러스터에 Kafka 가 없을 때의 첫 설치는 손으로 1회 → 301-kafka/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTags 4개가 스키마 required → 해시를 직접 넣는다
H=../.gitlab/scripts/dir-hash.sh; P=../data_pipeline
TAGS="--set-string imageTags.kafka=$(sh $H $P/data_layer_kafka) --set-string imageTags.schemaRegistry=$(sh $H $P/data_layer_kafka_schema_registry) --set-string imageTags.kafkaUi=$(sh $H $P/data_layer_kafka_ui) --set-string imageTags.kafkaExporter=$(sh $H $P/data_layer_kafka_exporter)"
helm lint 301-kafka -f values.common.yaml $TAGS

# 렌더링 확인
helm template kafka 301-kafka -f values.common.yaml $TAGS

# 배포 = develop merge → CD 잡 (kafka-green.sh → app set(태그 4개 한 번에) → sync → wait → kafka-green.sh)
# 수동이 필요하면 → 아래 2번의 kafka-green.sh 가 GREEN 인지 먼저 보고 CD 잡과 같은 3단계 (argocd 쪽 옵션은 --helm-set-string)
argocd app set  kafka ${TAGS//--set-string/--helm-set-string}
argocd app sync kafka
argocd app wait kafka --health

# 최초 기동 = 브로커 3대 동시(Parallel — 한 대씩 띄우면 첫 대가 쿼럼 과반 없이 Ready 가 못 돼 교착) → 토픽 Job(PostSync)이 계약 토픽 16개 생성
# 그 뒤의 변경은 kafka-2 → 1 → 0 롤링 (1대 약 15초, 2026-10-17 측정 전체 46초)


# =====================================================
# 2. 배포 상태 확인
# =====================================================

# ArgoCD 는 helm template 으로 렌더해 적용한다 → helm ls 에 kafka 릴리스는 없다
argocd app get kafka --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTags 4개 = 배포한 해시

# Kafka 전체 상태 (CD 잡과 같은 스크립트)
CI_PROJECT_DIR=.. KAFKA_GREEN_RETRIES=1 sh ../.gitlab/scripts/kafka-green.sh

→ [kafka] GREEN — brokers=3 / active controller=1 / URP=0


# =====================================================
# 3. Kafka Broker 확인 (검증)
# =====================================================

# StatefulSet + hostNetwork 확인
# → Broker 1개씩 지정 노드에 배치
# → Pod IP = Node IP
kubectl -n data-layer get pod -l app=kafka -o wide

# 예:
# kafka-0 → ap
# kafka-1 → s1
# kafka-2 → s2


# =====================================================
# 4. Local PV / PVC 확인 (검증)
# =====================================================

# Broker당 data / metadata PVC 2개
kubectl -n data-layer get pvc | grep kafka
→ Bound × 6

# 실제 Local PV 확인
kubectl get pv -l app.kubernetes.io/name=kafka

# StorageClass 확인
kubectl get sc kafka-local

→ no-provisioner / Retain


# =====================================================
# 5. KRaft Quorum 확인 (검증)
# =====================================================

kubectl -n data-layer exec kafka-0 -- \
  /opt/kafka/bin/kafka-metadata-quorum.sh \
  --bootstrap-server localhost:9092 describe --status

→ CurrentVoters = 3
→ LeaderId 정상


# =====================================================
# 6. Topic / Replication 확인 (검증)
# =====================================================

# Topic 목록
kubectl -n data-layer exec kafka-0 -- \
  /opt/kafka/bin/kafka-topics.sh \
  --bootstrap-server localhost:9092 --list

# 계약 Topic + Kafka 내부 Topic 확인

# Under-Replicated Partition 확인
kubectl -n data-layer exec kafka-0 -- \
  /opt/kafka/bin/kafka-topics.sh \
  --bootstrap-server localhost:9092 \
  --describe --under-replicated-partitions

→ 빈 출력 = URP 0 = 복제 정상


# =====================================================
# 7. 운영 도구 확인 (검증)
# =====================================================

kubectl -n data-layer rollout status \
  deploy/schema-registry \
  deploy/kafka-ui \
  deploy/kafka-exporter

→ 3개 모두 successfully rolled out

kubectl -n data-layer get svc \
  schema-registry kafka-ui kafka-exporter

# 브로커에는 Service 가 없다 (hostNetwork → 노드 IP:9092 직결 — 301-kafka README '브로커에는 Service 가 없다')
→ Schema Registry 9096
→ Kafka UI 9095
→ Kafka Exporter 9097


# =====================================================
# 8. Kafka UI 외부 접속 (검증)
# =====================================================

# Host 기반 Ingress 확인
kubectl -n data-layer get ingress kafka-ui

# HTTP 응답 확인 (노드 /etc/hosts → Ingress VIP)
curl -s -o /dev/null -w '%{http_code}\n' http://data-layer-kafka-ui

→ 200


# =====================================================
# 9. Node / JMX Exporter 확인 (검증)
# =====================================================

# hostNetwork 포트 확인
ss -lnt | grep -E ':(909[2-4]|9404)$'

→ 9092 / 9093 / 9094 / 9404 LISTEN

# Broker JVM Metrics 확인
curl -s http://192.168.56.38:9404/metrics | head -3

→ JMX Exporter 메트릭 출력
```

---

### 🔹4. 301-rustfs (S3)
- **RustFS 3노드 EC 2+1 → 소형 오브젝트 전용 S3** (`config` 설정·스키마 / `airflow-logs` Airflow 태스크 로그 — 데이터 레이크는 HDFS)
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **정적 Local PV + 파드 네트워크** → 노드끼리는 headless DNS, 클라이언트는 ClusterIP `rustfs`:9000 하나 · 노드 1대 장애까지 읽기·쓰기 유지, 2대면 정지 (→ `301-rustfs/README.md` · `RUNBOOK.md`)

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 노드 디스크 준비
# → Ansible rustfs_prereq 실행 (bin/start_rustfs_prereq.sh <경로> all)
# → /data/rustfs
# → root:root / 2770

# 2. Harbor 이미지 준비
# → MR CI 가 data_layer_rustfs 디렉토리 해시(12자리)를 태그로 빌드/Push (RustFS 1.0.3 + mc)
# → global.imageTag 를 쓰지 않는다 (imageTag 는 ArgoCD 앱 파라미터)

# 3. 300-data-layer-base 선행 배포
# → 공용 Secret 의 CDM_OBJSTORE_ACCESS_KEY / SECRET_KEY = RustFS 루트 자격증명
# → global.objstore.endpoint 가 301-rustfs Service 주소와 다르면 렌더 실패

# 4. 104-argocd 설치 + argocd/rustfs.yaml 등록
# → 클러스터에 RustFS 가 없을 때의 첫 설치는 손으로 1회 → 301-rustfs/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 schema 필수라 직접 넣는다
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_rustfs)
helm lint 301-rustfs -f values.common.yaml --set-string imageTag=$HASH

# 렌더링 확인
helm template rustfs 301-rustfs -f values.common.yaml --set-string imageTag=$HASH

# 배포 = develop merge → CD 잡 (rustfs-green.sh → app set → sync → wait → rustfs-green.sh)
# 수동이 필요하면 → 아래 4번이 3대 모두 200 인지 먼저 보고 CD 잡과 같은 3단계
argocd app set  rustfs --helm-set-string imageTag=$HASH
argocd app sync rustfs
argocd app wait rustfs --health

# 최초 기동 = 3대 동시(Parallel — 서로를 찾아야 Ready) → 버킷 Job(PostSync)이 config / airflow-logs 생성
# 그 뒤의 변경은 rustfs-2 → 1 → 0 롤링 (Ready 가 30초 유지돼야 다음 파드 — minReadySeconds)


# =====================================================
# 2. 배포 상태 확인
# =====================================================

# ArgoCD 는 helm template 으로 렌더해 적용한다 → helm ls 에 rustfs 릴리스는 없다
argocd app get rustfs --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = 배포한 해시


# =====================================================
# 3. 노드 / Local PV 확인
# =====================================================

# StatefulSet → 노드당 1개 (파드 네트워크 → Pod IP 는 노드 IP 가 아니다)
kubectl -n data-layer get pod -l app=rustfs -o wide

# 예:
# rustfs-0 → ap
# rustfs-1 → s1
# rustfs-2 → s2

kubectl -n data-layer get pvc -l app.kubernetes.io/name=rustfs
kubectl get pv -l app.kubernetes.io/name=rustfs
kubectl get sc rustfs-local

→ Bound × 3 / no-provisioner / Retain


# =====================================================
# 4. 쿼럼 확인 (CD 의 rustfs-green.sh 와 같은 확인)
# =====================================================

# 노드에서는 클러스터 DNS 가 안 풀려 파드 안에서 부른다 (이미지에 curl 포함)
kubectl -n data-layer exec rustfs-0 -- sh -c 'for i in 0 1 2; do curl -s -o /dev/null -w "rustfs-$i ready %{http_code}\n" http://rustfs-$i.rustfs-headless.data-layer.svc.cluster.local:9000/health/ready; done; curl -s -o /dev/null -w "cluster write %{http_code}\n" http://127.0.0.1:9000/minio/health/cluster'

→ rustfs-0/1/2 ready 200
→ cluster write 200 (쓰기 쿼럼 + 잠금)


# =====================================================
# 5. 버킷 / 만료 / config 시드 확인
# =====================================================

# mc 는 이미지에 포함 → 설정은 /tmp 에 (이미지 사용자 uid 10001)
R='export MC_CONFIG_DIR=/tmp/.mc; mc alias set local http://127.0.0.1:9000 "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY" >/dev/null;'
kubectl -n data-layer exec rustfs-0 -- sh -c "$R mc ls local"
kubectl -n data-layer exec rustfs-0 -- sh -c "$R mc ilm rule ls local/airflow-logs"
kubectl -n data-layer exec rustfs-0 -- sh -c "$R mc ls -r local/config"

→ airflow-logs/ · config/ · harbor-backup/
→ 만료 30일 규칙 1개
→ config/… · schemas/… · schemas/raw/… (비어 있으면 301-rustfs/README.md '버킷' 의 시드)


# =====================================================
# 6. Service 확인
# =====================================================

kubectl -n data-layer get svc,endpoints rustfs rustfs-headless

→ rustfs          ClusterIP 9000 / ENDPOINTS 3개 (Ready 파드만)
→ rustfs-headless None       / Ready 전에도 공개 (publishNotReadyAddresses)

# 클러스터 내부 접속 주소 = global.objstore.endpoint
→ http://rustfs.data-layer.svc.cluster.local:9000


# =====================================================
# 7. 노드 1대 장애 (검증)
# =====================================================

# 1대를 내려도 읽기·쓰기가 이어지는지 → 301-rustfs/RUNBOOK.md '1대 재시작 리허설'
# 노드가 죽으면 파드는 옮겨 가지 않는다 (PV 가 노드에 고정) → 남은 2대가 서비스, 복귀하면 같은 디스크로 붙는다
# [주의] 2대를 동시에 내리지 않는다 → 쓰기·잠금 쿼럼(2)이 깨져 전체가 멈춘다
```

---

### 🔹5. 301-elasticsearch (Elasticsearch)
- **Elasticsearch 3-Node 클러스터 (master+data)**
- **hostNetwork + Local PV 사용, 데이터 복제는 Elasticsearch가 담당**

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 노드 디스크 준비
# → 각 노드에 ES 데이터 디렉토리 생성
# → Ansible elasticsearch_prereq 실행
# → /data/elasticsearch
# → root:root / 2770

# 2. hostNetwork 포트 확인
# → 9200(HTTP), 9300(Transport) 미사용 확인

# 3. Harbor 이미지 준비
# → MR CI 가 data_layer_elasticsearch 디렉토리 해시(12자리)를 태그로 빌드/Push
# → global.imageTag 를 쓰지 않는다 (imageTag 는 ArgoCD 앱 파라미터)

# 4. 300-data-layer-base 선행 배포
# → data-layer Namespace 생성
# → ES 설정은 차트에서 직접 주입

# 5. 커널 설정
# → vm.max_map_count >= 262144
# → 미달 시 ES 부트스트랩 검사 실패

# 6. 104-argocd 설치 + argocd/elasticsearch.yaml 등록


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# values.common.yaml → global.* 주입 / imageTag 는 schema 필수라 직접 넣는다
# → 노드 IP는 global.nodes에서 파생
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_elasticsearch)
helm lint 301-elasticsearch -f values.common.yaml --set-string imageTag=$HASH

# 렌더링 확인
helm template elasticsearch 301-elasticsearch -f values.common.yaml --set-string imageTag=$HASH

# 배포 = develop merge → CD 잡 (helm install 을 직접 하지 않는다)
# 수동이 필요하면 → CD 잡과 같은 3단계
argocd app set  elasticsearch --helm-set-string imageTag=$HASH
argocd app sync elasticsearch
argocd app wait elasticsearch --health


# =====================================================
# 2. 배포 상태 확인
# =====================================================

# ArgoCD 는 helm template 으로 렌더해 적용한다 → helm ls / status 는 배포 상태를 반영하지 않는다
argocd app get elasticsearch --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = 배포한 해시


# =====================================================
# 3. ES 노드 확인
# =====================================================

# StatefulSet + hostNetwork 확인
# → ordinal과 nodeNames를 1:1 매핑
# → Pod IP = Node IP
kubectl -n data-layer get pod -l app=elasticsearch -o wide

# 예:
# elasticsearch-0 → ap
# elasticsearch-1 → s1
# elasticsearch-2 → s2


# =====================================================
# 4. Local PV / PVC 확인
# =====================================================

# 노드별 data PVC 확인
kubectl -n data-layer get pvc -l app.kubernetes.io/name=elasticsearch

→ Bound × 3

# Local PV 확인
# → 각 PVC가 해당 노드의 PV에 고정
kubectl get pv -l app.kubernetes.io/name=elasticsearch

# StorageClass 확인
# → 동적 프로비저닝 없음 / 삭제 후 PV 유지
kubectl get sc elasticsearch-local

→ no-provisioner / Retain


# =====================================================
# 5. 클러스터 / 마스터 확인
# =====================================================

# 클러스터 상태 확인
curl -s '192.168.56.38:9200/_cluster/health?pretty'

→ status = green
→ number_of_nodes = 3

# 노드 및 마스터 확인
curl -s '192.168.56.38:9200/_cat/nodes?v'

→ 3개 노드
→ master 열의 * = 현재 마스터


# =====================================================
# 6. 복제 확인
# =====================================================

# 테스트 인덱스 생성
# → replica 1개 생성
curl -s -X PUT '192.168.56.38:9200/_test' \
  -H 'Content-Type: application/json' \
  -d '{"settings":{"number_of_shards":1,"number_of_replicas":1}}'

# Primary / Replica 배치 확인
# → 서로 다른 노드에 배치되어야 함
curl -s '192.168.56.38:9200/_cat/shards/_test?v'

→ p / r 각 1개
→ STARTED
→ 서로 다른 node

# 테스트 인덱스 삭제
curl -s -X DELETE '192.168.56.38:9200/_test'


# =====================================================
# 7. Service 확인
# =====================================================

# HTTP 9200 접근용 ClusterIP
# → Ready 노드의 9200으로 연결
kubectl -n data-layer get svc,endpoints elasticsearch

→ 9200 / ENDPOINTS 3개

# 9300 Transport는 Service 없이 노드 IP로 직접 통신
# → seed_hosts에 각 노드 IP 사용


# =====================================================
# 8. 노드 포트 확인
# =====================================================

# hostNetwork 포트 확인
ss -lnt | grep -E ':(9200|9300)$'

→ 9200 / 9300 LISTEN
```


---

### 🔹6. 301-neo4j (Graph DB)
- **Neo4j 단일 인스턴스(Community) → 307 graph 컨슈머의 적재 대상**
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **Deployment(Recreate) + Longhorn RWO PVC** → 장애 시 파드가 다른 노드에서 같은 볼륨을 붙여 재기동 (→ `301-neo4j/README.md` · `RUNBOOK.md`)

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. Longhorn 준비
# → StorageClass longhorn (Immediate — sync-wave 0 의 PVC 가 파드 없이 Bound 된다)
# → 3노드 Instance Manager Ready
# → Local PV 가 아니므로 노드 디렉토리 생성 불필요

# 2. Harbor 이미지 준비
# → MR CI 가 data_layer_neo4j 디렉토리 해시(12자리)를 태그로 빌드/Push (neo4j:5.26.30-community)
# → global.imageTag 를 쓰지 않는다 (imageTag 는 ArgoCD 앱 파라미터)

# 3. 300-data-layer-base 선행 배포
# → Neo4j 계정은 공용 Secret 의 PLATFORM_NEO4J_USER/PASSWORD (사용자명 neo4j 고정 → NEO4J_AUTH 로 조립)
# → 300 이 같은 계정과 PLATFORM_NEO4J_URI 를 307 graph 컨슈머에 제공

# 4. 104-argocd 설치 + argocd/neo4j.yaml 등록
# → 클러스터에 Neo4j 가 없을 때의 첫 설치 → 301-neo4j/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 schema 필수라 직접 넣는다
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_neo4j)
helm lint 301-neo4j -f values.common.yaml --set-string imageTag=$HASH

# 렌더링 확인
helm template neo4j 301-neo4j -f values.common.yaml --set-string imageTag=$HASH

# 배포 = develop merge → CD 잡 (app set → sync → wait — 앞뒤 상태 확인 없음)
# 수동이 필요하면 CD 잡과 같은 3단계
argocd app set  neo4j --helm-set-string imageTag=$HASH
argocd app sync neo4j
argocd app wait neo4j --health

# 순서 = sync-wave: PVC(0, Bound 까지 대기) → Service·Deployment(1)
# 이미지·파드 템플릿이 바뀌면 Recreate → 기존 파드 종료 후 새 파드 (짧은 중단)
# Healthy = readiness 의 첫 쿼리 성공 → 600초 안에 안 되면 Degraded 로 CD 실패


# =====================================================
# 2. 배포 상태 확인
# =====================================================

# ArgoCD 는 helm template 으로 렌더해 적용한다 → helm ls 에 neo4j 릴리스는 없다
argocd app get neo4j --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = 배포한 해시


# =====================================================
# 3. Pod / PVC 확인
# =====================================================

# Pod 1개 / PVC 1개 / ClusterIP 로 내부 접근
kubectl -n data-layer get pod,pvc,svc -l app=neo4j -o wide

→ Pod 1/1 Running
→ PVC Bound (longhorn 20Gi)
→ Service 7687 / 7474

# Longhorn 볼륨 상태 확인
kubectl -n longhorn-system get volumes.longhorn.io \
  -o custom-columns=NAME:.metadata.name,STATE:.status.state,ROBUSTNESS:.status.robustness,NODE:.status.currentNodeID

→ attached / healthy


# =====================================================
# 4. 접속 확인 (readiness 와 같은 확인)
# =====================================================

# readiness = 첫 Ready 전 컨슈머 계정으로 RETURN 1 → 통과하면 /tmp/seen-ready (그 뒤로는 Bolt 포트만)
kubectl -n data-layer exec deploy/neo4j -- ls /tmp/seen-ready
kubectl -n data-layer exec deploy/neo4j -- \
  sh -c 'cypher-shell -u "$PLATFORM_NEO4J_USER" -p "$PLATFORM_NEO4J_PASSWORD" "RETURN 1"'

→ 1

# Browser / Bolt 로컬 접속
# → 외부 노출 없이 port-forward 사용
kubectl -n data-layer port-forward svc/neo4j 7474:7474 7687:7687

# → Browser: http://localhost:7474
# → Bolt: bolt://localhost:7687


# =====================================================
# 5. Graph Consumer 전환
# =====================================================

# URI 변경 후 Consumer 재기동
# → 300 은 helm 이고 변경은 자동 롤아웃되지 않음
helm upgrade data-layer-base ./300-data-layer-base \
  -f values.common.yaml -f values.common.secret.yaml \
  -n default

kubectl -n data-layer rollout restart deploy/cdm-consumer-graph

# 새 URI 확인
kubectl -n data-layer exec deploy/cdm-consumer-graph -- \
  env | grep NEO4J_URI

→ bolt://neo4j.data-layer.svc.cluster.local:7687


# =====================================================
# 6. 노드 장애 전환
# =====================================================

# Pod 이동 확인
# → Node 장애 시 Pod 재스케줄
# → Longhorn PVC를 새 Node에 재연결
kubectl -n data-layer get pod -l app=neo4j -o wide -w

→ 다른 Node에서 Running → 첫 쿼리 성공 후 1/1
→ 동일 PVC 연결

# 예상 복구 시간은 Node 장애 감지 + Pod 퇴거 + 볼륨 재연결에 따라 결정
# → 검증·판정·복구 절차는 301-neo4j/RUNBOOK.md (ap 에 떠 있으면 cordon 후 옮기고 시작)
# [주의] Argo 앱을 지워도 PVC 는 남는다(Delete=false) → kubectl delete pvc 는 그래프 데이터 삭제
```

---

### 🔹7. 302-monitoring

- 모니터링 3종 (`Alloy` / `Prometheus` / `Grafana`) 프로비저닝
  - 수집 → `Alloy` (데몬셋, hostNetwork `:12345`)
  - 메트릭 시계열 저장 → `Prometheus` (디플로이먼트)
  - 시각화 → `Grafana` (디플로이먼트)
  - Airflow 가 보내는 `StatsD` 수신 → `statsd-exporter` (디플로이먼트 1개, 2026-11-16)
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **sync-wave: ConfigMap·PVC(0) → Prometheus(1) → Grafana·Alloy(2)** → DaemonSet 은 Argo 에서 Degraded 가 없어 마지막 (→ `302-monitoring/README.md` '설계')
- `Prometheus/Grafana` 는 `values.yaml` 의 `nodeNames(nodeAffinity)`로 배치 노드를 고정 (`Alloy` 는 `DaemonSet` 이라 대상이 아님)
- **설정 `ConfigMap` 3종(`alloy-config`/`prometheus-config`/`grafana-datasource`)을 이 차트가 소유 → 파드의 `checksum` 어노테이션이 해시를 들고 있어 merge 후 Argo sync 만으로 롤아웃**
- **대시보드 JSON · 알림 설정(규칙 / 연락처 / 정책)은 Grafana 이미지에 굽는다** → 알림은 Discord(웹훅 URL = 300 공유 Secret `DISCORD_WEBHOOK_URL`, 연락처는 webhook + Discord JSON 페이로드) (→ `302-monitoring/README.md` '알림')
  - 컴포넌트별 대시보드 + 알림 규칙: MetalLB(A1~A6) · PostgreSQL / CNPG(P1~P6) · Kafka(K1~K6 · L1~L3) · Airflow(AF1~AF6 · R1) → 정리 문서 `docs/monitoring/<컴포넌트>.md`(저장소 루트)

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. Longhorn 준비
# → StorageClass longhorn (Immediate — sync-wave 0 의 PVC 가 파드 없이 Bound 된다)

# 2. 노드 inotify 한도 (Ansible user_open_files — fs.inotify.max_user_instances 512)
# → 커널 기본 128 은 root(containerd-shim 등)가 거의 다 써서 Alloy 의 cAdvisor 가 기동 실패한다
# → 노드 포트 12345 가 비어 있어야 한다 (ss -lnt)

# 3. Harbor 이미지 준비
# → MR CI 가 data_layer_{alloy,prometheus,grafana,statsd_exporter} 디렉토리 해시(12자리)를 태그로 빌드/Push
# → global.imageTag 를 쓰지 않는다 (imageTags.* 4개는 ArgoCD 앱 파라미터)

# 4. 300-data-layer-base 선행 배포
# → Grafana 계정(GF_SECURITY_ADMIN_*) · GRAFANA_URL · Prometheus SD 권한(ClusterRoleBinding)
# → 권한이 없으면 파드는 정상 기동한 채 /targets 만 조용히 빈다

# 5. 104-argocd 설치 + argocd/monitoring.yaml 등록
# → 클러스터에 모니터링이 없을 때의 첫 설치 → 302-monitoring/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTags 4개는 schema 필수라 직접 넣는다
SETS=$(for d in alloy prometheus grafana; do echo "--set-string imageTags.$d=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_$d)"; done)
SETS="$SETS --set-string imageTags.statsdExporter=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_statsd_exporter)"
helm lint 302-monitoring -f values.common.yaml $SETS

# 렌더링 확인
helm template monitoring 302-monitoring -f values.common.yaml $SETS

# 배포 = develop merge → CD 잡 (app set → sync → wait — 앞뒤 상태 확인 없음)
# 수동이 필요하면 CD 잡과 같은 3단계
argocd app set  monitoring $(echo $SETS | sed 's/--set-string/--helm-set-string/g')
argocd app sync monitoring
argocd app wait monitoring --health

# 순서 = sync-wave: PVC(0, Bound 까지 대기) → Prometheus(1, Ready 까지 대기) → Grafana·Alloy(2)
# Prometheus·Grafana 는 Recreate (짧은 중단), Alloy 는 노드 하나씩 (readiness = 스크랩 경로 응답)
# Deployment 는 600초 안에 Ready 가 안 되면 Degraded 로 CD 실패 / DaemonSet 은 막히면 타임아웃까지 기다린다


# =====================================================
# 2. 배포 상태 확인
# =====================================================

# ArgoCD 는 helm template 으로 렌더해 적용한다 → helm ls 에 monitoring 릴리스는 없다
argocd app get monitoring --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTags.* = 배포한 해시 4개


# =====================================================
# 3. 워크로드 / PVC 확인
# =====================================================

# Alloy 는 모든 Node 에 1개 / Prometheus(s1)·Grafana(s2) 는 지정 Node 에 1개 / statsd-exporter 는 아무 Node 에 1개
kubectl -n data-layer get pod -o wide -l 'app in (alloy,prometheus,grafana,statsd-exporter)'

# Prometheus·Grafana PVC 가 Longhorn 에 바인딩됐는지 (Argo 앱을 지워도 남는다 — Delete=false)
kubectl -n data-layer get pvc prometheus-data grafana-data


# =====================================================
# 4. 수집 대상 확인 (readiness 로 못 잡는 '/targets 가 빈다' 확인)
# =====================================================

# 잡별 up 수 (첫 수집은 scrapeInterval 60초 뒤)
curl -s http://data-layer-prometheus/api/v1/targets | python3 -c "
import sys, json, collections
c = collections.Counter((t['labels']['job'], t['health']) for t in json.load(sys.stdin)['data']['activeTargets'])
for (job, h), n in sorted(c.items()): print(f'{job:16} {h:7} {n}')"

→ 2026-10-27: alloy-node 3 · alloy-cadvisor 3 · kafka-jmx 3 · kafka-exporter 1 · cnpg-operator 1 = 11개 up
  (postgres 잡은 303 이 없으면 대상 0 / 전부 비어 있으면 300 의 RBAC 확인)
→ 2026-11-10: 위 11개 + postgres 2 · metallb 4 · postgres-svc 2 = 19개 up
→ 2026-11-16: 위 19개 + statsd-exporter 1 · argocd 1 = 21개 up (airflow_* 메트릭은 304 가 StatsD 로 보내야 생긴다)


# =====================================================
# 5. Grafana 확인
# =====================================================

curl -s http://data-layer-grafana/api/health      # {"database": "ok", ...}

# Grafana → Prometheus 는 Service FQDN (외부 이름 X)
kubectl -n data-layer get cm grafana-datasource \
  -o jsonpath='{.data.datasource\.yml}' | grep url

→ http://prometheus.data-layer.svc.cluster.local:9090

# 대시보드 4종(MetalLB · PostgreSQL · Kafka · Airflow) + 알림 규칙 26개(MetalLB 6 · PostgreSQL 6 · Kafka 9 · Airflow 5)는 이미지에 구워져 자동 프로비저닝
# http://data-layer-grafana  (화면에서 고친 대시보드는 그 JSON 파일이 바뀌는 배포 때 파일 내용으로 덮인다 → 남길 변경은 export 해 파일로)

# [주의] Argo 앱을 지워도 PVC 는 남는다(Delete=false) → kubectl delete pvc 는 대시보드·메트릭 삭제
```

---

### 🔹 8. 303-postgres
- **CNPG PostgreSQL 클러스터(primary 1 + replica 1) → 메타 DB 3종(`airflow` · `data_layer` · `iceberg_catalog`)**
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **롤링은 CNPG 오퍼레이터가 한다** → replica 먼저 → primary 는 switchover (readiness = 스트리밍 따라잡음) (→ `303-postgres/README.md` · `RUNBOOK.md`)

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 103-cnpg 설치 (CRD · 오퍼레이터 — 없으면 "no matches for kind Cluster")
# → helm template 은 CRD 를 검증하지 않는다 → 아래 서버 dry-run 으로 확인

# 2. 300-data-layer-base 선행 배포
# → Secret data-layer-postgres-app-user (basic-auth — CNPG 가 role 생성·비밀번호 동기화에 사용)
# → 300 이 같은 clusterName 으로 COLLECTOR_DB_HOST · PLATFORM_PG_DSN · ICEBERG_CATALOG_URI 를 조립

# 3. 102-ingress 의 VIP 풀 postgres-vip (.241 — values externalIp 와 같은 값)

# 4. Harbor 이미지 준비
# → MR CI 가 태그 <PG 버전>-<data_layer_postgres 디렉토리 해시> 로 빌드/Push (postgres:16.15-bookworm + TimescaleDB 2.29.0)
# → CNPG 는 태그 앞 숫자를 PG 버전으로 읽는다 → 해시만 쓰면 거부되거나 메이저로 오인 (PG 버전은 postgres-tag.sh 가 Dockerfile FROM 에서)

# 5. 104-argocd 설치 + argocd/postgres.yaml 등록
# → 클러스터에 PostgreSQL 이 없을 때의 첫 설치 → 303-postgres/README.md '첫 설치'
# → 노드 선행(Ansible) 없음 — local-path 가 /opt/local-path-provisioner 를 스스로 만든다


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 schema 필수 (<숫자>.<숫자>-<해시 12자리>) → 직접 넣는다
TAG=$(sh ../.gitlab/scripts/postgres-tag.sh ../data_pipeline/data_layer_postgres)
helm lint 303-postgres -f values.common.yaml --set-string imageTag=$TAG

# 렌더 + CNPG 웹훅 검증 (CR 이라 서버 dry-run 까지)
helm template postgres 303-postgres -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -

# 배포 = develop merge → CD 잡 (app set → sync → wait → postgres-green.sh — 앞 상태 확인 없음)
# 수동이 필요하면 CD 잡과 같은 순서
argocd app set  postgres --helm-set-string imageTag=$TAG
argocd app sync postgres
argocd app wait postgres --health

# sync-wave 없음 → 파드·PVC·-rw/-ro/-r 순서는 오퍼레이터가 Cluster 를 보고 지킨다
# 이미지 변경 = replica 교체 → switchover → 옛 primary 교체 (Degraded 없이 Progressing 만, 쓰기 중단 약 3초 — 2026-10-28 실측)
# 재시작이 필요한 파라미터 변경은 "Applying configuration" = Degraded → CD 실패 가능 (롤링은 계속 → healthy 뒤 Retry)


# =====================================================
# 2. 배포 상태 확인
# =====================================================

# ArgoCD 는 helm template 으로 렌더해 적용한다 → helm ls 에 postgres 릴리스는 없다
argocd app get postgres --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = <PG 버전>-<해시>

kubectl -n data-layer get cluster,database

→ Cluster in healthy state / READY 2
→ Database airflow · iceberg_catalog APPLIED true


# =====================================================
# 3. Pod / PVC / Service 확인
# =====================================================

kubectl -n data-layer get pods -l cnpg.io/cluster=data-layer-postgres -o wide -L cnpg.io/instanceRole

→ 2/2 Running (s1 · s2 에 하나씩 — primary 위치는 switchover 마다 바뀐다)

kubectl -n data-layer get pvc,svc | grep data-layer-postgres

→ PVC 2개 Bound (local-path 40Gi — 주인은 Cluster)
→ -rw / -ro / -r / -metrics / -external (EXTERNAL-IP 192.168.0.241)


# =====================================================
# 4. 복제 / DB 확인
# =====================================================

P=$(kubectl -n data-layer get cluster data-layer-postgres -o jsonpath='{.status.currentPrimary}')
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -c "SELECT application_name, state, replay_lag FROM pg_stat_replication;"

→ replica 1줄 streaming

kubectl -n data-layer exec $P -c postgres -- psql -U postgres -d data_layer -c '\dt data_pipeline.*'

→ collect_job / realtime_source / data_lineage (owner data_layer)

# CD 와 같은 green (저장소 루트에서)
cd .. && CI_PROJECT_DIR=$PWD GITLAB_SCRIPTS_DIR=$PWD/.gitlab/scripts APP_IMAGE_DIR=$PWD/data_pipeline/data_layer_postgres \
  APP_IMAGE_TAG_SCRIPT=postgres-tag.sh ARGOCD_APP=postgres POSTGRES_GREEN_RETRIES=1 sh .gitlab/scripts/postgres-green.sh; cd -

→ [postgres] GREEN — data-layer-postgres Ready 2/2 · 전부 <태그>


# =====================================================
# 5. 접속
# =====================================================

# 클러스터 내부 → data-layer-postgres-rw.data-layer.svc.cluster.local:5432 (300 의 COLLECTOR_DB_HOST)
# 클러스터 외부 → VIP (앱 계정만 — postgres 슈퍼유저는 원격 로그인 불가)
psql "host=192.168.0.241 port=5432 dbname=data_layer user=data_layer"


# =====================================================
# 6. 계획된 switchover / failover
# =====================================================

# 계획된 switchover = 롤링 재시작 (replica 교체 → switchover → 옛 primary 교체)
kubectl -n data-layer annotate cluster data-layer-postgres kubectl.kubernetes.io/restartedAt="$(date -u +%FT%TZ)" --overwrite
argocd app wait postgres --health --timeout 900

# failover 테스트 = primary 파드 삭제 (Argo 는 그동안 "Failing over" = Degraded → CD 와 겹치지 않게)
kubectl -n data-layer delete pod $P
kubectl -n data-layer get cluster data-layer-postgres -w

# [주의] Argo 앱을 지워도 Cluster 는 남는다 (Delete=false · Prune=false)
#        kubectl delete cluster 는 PVC 까지 지운다 → 데이터 소실 (백업 없음 — RUNBOOK.md)
```


---

### 🔹 9. 304-airflow
- **Airflow 3.1.5** → `KubernetesExecutor` 기반 (태스크마다 파드, 장애 알림 `logwriterdetail` 만 `LocalExecutor` 로 scheduler 안에서)
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **순서 = sync-wave** → Secret·ConfigMap·Service(0) → 초기화 Job(Argo Sync 훅 1 — `db migrate`, 성공해야 다음) → 코어 4종·Ingress(2) (→ `304-airflow/README.md`)
- **메타DB:** `CNPG PostgreSQL`(303-postgres) / **로그:** `RustFS S3`(`301-rustfs` `airflow-logs`, 30일 `ILM`)
- **DAG/코드:** 각 노드 `hostPath` `/data_layer_project/data_pipeline/data_layer_airflow` (이미지에 없다 → 반영은 rsync, 배포가 아니다)
  - `ap`: 원본 (모노레포 체크아웃 — 저장 = 3노드 반영)
  - `s1`/`s2`: `304-airflow-rsync` 가 맞추는 사본
- **감시:** Secret 의 `AIRFLOW__METRICS__STATSD_*`(주소 `global.statsd`) → `302` statsd-exporter → 대시보드 `data-layer-airflow` + 알림 AF1~AF6 (→ `docs/monitoring/airflow.md` — `302` 가 먼저 떠 있어야 한다)

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 필수 선행 스택
# - 300-data-layer-base : 공통 Secret/ConfigMap(envFrom), 태스크 파드 권한
# - 303-postgres        : Airflow 메타DB (Database CR airflow — 없으면 초기화 Job 이 300초 대기 후 실패, 코어는 안 깔린다)
# - 301-rustfs          : airflow-logs 버킷

# 2. DAG/코드를 모든 노드에 동기화 (type: Directory → 경로 없는 노드엔 파드가 안 뜬다)
bin/start_airflow_repo_prereq.sh /data_layer_project/Infrastructure-as-Code-Ansible all

for n in ap s1 s2; do
  ssh root@$n 'echo -n "$(hostname): "; ls /data_layer_project/data_pipeline/data_layer_airflow/dags | wc -l'
done

# 3. Harbor 이미지 준비
# → MR CI 가 태그 = 빌드 입력 3파일(Dockerfile · Dockerfile.dockerignore · requirements.txt) 해시로 빌드/Push (airflow-tag.sh)
# → 폴더 전체 해시가 아니다 → DAG 코드는 해시에 없어 코드만 바뀐 커밋은 재빌드·롤링이 없다
# → global.imageTag 를 쓰지 않는다 (imageTag 는 ArgoCD 앱 파라미터)

# 4. 104-argocd 설치 + argocd/airflow.yaml 등록
# → 클러스터에 Airflow 가 없을 때의 첫 설치 → 304-airflow/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 schema 필수 (해시 12자리) → 직접 넣는다
TAG=$(sh ../.gitlab/scripts/airflow-tag.sh ../data_pipeline/data_layer_airflow)
helm lint 304-airflow -f values.common.yaml --set-string imageTag=$TAG
helm template airflow 304-airflow -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -

# 배포 = develop merge → CD 잡 (app set → sync → wait — 앞뒤 상태 확인 없음: readiness 가 곧 green)
# 수동이 필요하면 CD 잡과 같은 순서
argocd app set  airflow --helm-set-string imageTag=$TAG
argocd app sync airflow
argocd app wait airflow --health

# sync 마다 초기화 Job(Sync 훅)이 다시 돈다 → migrate 할 게 없으면 수 초, 실패하면 sync 실패 · 코어는 옛 파드 그대로
# 2026-11-01 첫 설치: Job 완료와 같은 초에 코어 생성 · 재시작 0 (helm 시절의 migrate 전 CrashLoop 이 사라졌다)


# =====================================================
# 2. 배포 상태 확인
# =====================================================

# ArgoCD 는 helm template 으로 렌더해 적용한다 → helm ls 에 airflow 릴리스는 없다
argocd app get airflow --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = <해시 12자리>

kubectl -n data-layer get deploy,job,svc,ing -l app.kubernetes.io/name=airflow
kubectl -n data-layer get pod -l app.kubernetes.io/name=airflow -o wide

→ api-server 1/1 · scheduler 1/1 · dag-processor 1/1 · triggerer 0/0 · airflow-init Completed (재시작 0)

# 초기화 Job 확인 (마지막 sync 것 — 첫 설치 뒤엔 "airflow already exist in the db" 가 정상)
kubectl -n data-layer logs job/airflow-init | tail -5


# =====================================================
# 3. Airflow 정상 동작 확인
# =====================================================

# API / 전체 헬스 (인증 없음, HTTP 는 늘 200 → 본문의 status 를 본다)
curl -s http://data-layer-airflow/api/v2/monitor/health

→ metadatabase · scheduler · dag_processor = healthy (triggerer 는 0개라 null)

# Scheduler 헬스 (자기 heartbeat 가 살아 있어야 200 — readiness 와 같은 경로)
kubectl -n data-layer exec deploy/airflow-scheduler -- \
  curl -s -o /dev/null -w '%{http_code}\n' localhost:8974/health

# 이미지 · 계정
kubectl -n data-layer exec deploy/airflow-scheduler -- airflow version      # Dockerfile FROM 과 같은 버전
kubectl -n data-layer exec deploy/airflow-scheduler -- airflow users list   # 초기화 Job 의 계정 생성은 실패해도 Job 이 성공한다 → 여기서 본다

# DAG 마운트 및 Import 상태
kubectl -n data-layer exec deploy/airflow-dag-processor -- \
  ls /opt/airflow/dags

kubectl -n data-layer exec deploy/airflow-dag-processor -- \
  airflow dags list

kubectl -n data-layer exec deploy/airflow-dag-processor -- \
  airflow dags list-import-errors

# Variable / Connection 확인
kubectl -n data-layer exec deploy/airflow-scheduler -- \
  airflow variables get collector_db_query

kubectl -n data-layer exec deploy/airflow-scheduler -- \
  airflow connections get collector_db

kubectl -n data-layer exec deploy/airflow-scheduler -- \
  airflow connections get objstore_logs


# =====================================================
# 4. DAG 실행 검증
# =====================================================

# DAG 은 생성 시 paused → unpause 하면 catchup=False 라 직전 구간 정기 실행이 하나 생긴다
# → 수동 trigger 대신 이걸 쓴다: 3.1.5 의 수동 trigger 는 logical_date 를 비운 채 실행을 만들어
#   logical_date 로 시각을 계산하는 DAG(Batch_Data_Collector) 이 깨질 수 있다
# → collect_job 이 0건이면 수집·발행 없이 빈 실행으로 끝난다 (2026-11-01 이 방식으로 9초 success)
kubectl -n data-layer exec deploy/airflow-scheduler -- \
  airflow dags unpause Batch_Data_Collector

# KubernetesExecutor: Task마다 Worker Pod 생성 (성공하면 지워진다)
kubectl -n data-layer get pod \
  -l app.kubernetes.io/component=worker -w

kubectl -n data-layer exec deploy/airflow-scheduler -- \
  airflow dags list-runs Batch_Data_Collector

# 운영 시작 전이면 다시 멈춘다
kubectl -n data-layer exec deploy/airflow-scheduler -- \
  airflow dags pause Batch_Data_Collector


# =====================================================
# 5. RustFS 로그 확인
# =====================================================

# Worker 종료 후 S3 로그 업로드 확인
R='export MC_CONFIG_DIR=/tmp/.mc; mc alias set local http://127.0.0.1:9000 "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY" >/dev/null;'
kubectl -n data-layer exec rustfs-0 -- sh -c "$R mc ls -r local/airflow-logs"

→ dag_id=<DAG>/run_id=<run>/task_id=<task>/attempt=1.log

# 30일 만료 정책 확인
kubectl -n data-layer exec rustfs-0 -- sh -c "$R mc ilm rule ls local/airflow-logs"

# 로그가 없으면 Worker 로그와 Airflow UI의 S3 오류 확인 (원격 로그 핸들러 = 베이스 이미지의 amazon 프로바이더)


# =====================================================
# 6. DAG / 코드 반영
# =====================================================

# 코드 변경 → 원본(ap 모노레포 체크아웃)에 저장하면 304-airflow-rsync 가 3노드에 맞춘다 (이미지 재빌드·배포 없음)
kubectl -n data-layer logs deploy/airflow-rsync --tail=4      # OK 2줄 = 전 노드 반영

# Sync Pod 를 쓸 수 없을 때만 수동 보조
bin/start_airflow_repo_prereq.sh /data_layer_project/Infrastructure-as-Code-Ansible sync

# 모든 노드의 hostPath가 동일해야 함
# Task Pod는 실행된 노드의 hostPath를 사용

# requirements.txt · Dockerfile 변경은 MR → merge (새 태그 빌드 → CD 가 Job 으로 먼저 migrate → 코어 롤링)


# =====================================================
# 7. 운영
# =====================================================

# values 변경 = MR → merge → CD (checksum/* 가 바뀐 파드만 롤아웃)
# values.common.yaml 만 바뀐 merge 는 CD 가 안 돈다 → 직접 sync
argocd app sync airflow

# 실패한 Worker Pod 정리
kubectl -n data-layer delete pod \
  -l app.kubernetes.io/component=worker \
  --field-selector=status.phase=Failed

# Deferrable Operator 사용 시 triggerer 필요 (replicas 1 — startupProbe 는 이미 있다)
# DELETE_WORKER_PODS_ON_FAILURE=False → 실패 Worker는 남겨둠

# [주의] helm install/upgrade/uninstall 금지 (Argo 앱)
# Argo 앱을 지워도 메타DB / RustFS 로그 / hostPath 코드는 유지 (PVC 없음)
# 초기화 Job 은 훅이라 남을 수 있다 → kubectl -n data-layer delete job airflow-init
```

---

### 🔹 10. 304-airflow-rsync
- **Airflow DAG/코드 디렉토리 노드 간 동기화 (rsync Sync Pod 1개)**
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **순서 = sync-wave** → 스크립트 ConfigMap(0) → Deployment(1) (→ `304-airflow-rsync/README.md`)
- **원본** = `ap` 의 모노레포 체크아웃 `/data_layer_project/data_pipeline/data_layer_airflow` → `inotify` 로 감시, 저장 5초 뒤 `rsync over SSH` 로 `s1/s2` 에 전파
  - 변경이 없어도 `intervalSeconds(1800s)` 마다 전체 동기화, 실패하면 `retrySeconds(30s)` 뒤 재시도
  - `READY 1/1` = 전 노드 동기화 성공 = Argo `Healthy`
- **감시:** 메트릭 없이 `302` argocd 잡의 `argocd_app_info{name="airflow-rsync"}` → Healthy 아님 10분이면 알림 R1 (재시도 리허설 2026-11-17 — 해제 15초 만에 Ready)

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 노드 디렉토리 (s1/s2 엔 부모 경로까지) — 없으면 rsync 가 실패하고 304 파드가 안 뜬다
bin/start_airflow_repo_prereq.sh /data_layer_project/Infrastructure-as-Code-Ansible all

# 2. ap 의 root 키(/root/.ssh/id_ed25519)로 s1/s2 비대화형 SSH
ssh -o BatchMode=yes root@s1 true && ssh -o BatchMode=yes root@s2 true

# 3. Harbor 이미지 준비
# → MR CI 가 data_layer_rsync 폴더 해시로 빌드/Push (Harbor 이름 rsync — 앱 이름 airflow-rsync 와 다르다)
# → global.imageTag 를 쓰지 않는다 (imageTag 는 ArgoCD 앱 파라미터)

# 4. 104-argocd 설치 + argocd/airflow-rsync.yaml 등록
# → 클러스터에 없을 때의 첫 설치 → 304-airflow-rsync/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 schema 필수 (해시 12자리) → 직접 넣는다
TAG=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_rsync)
helm lint 304-airflow-rsync -f values.common.yaml --set-string imageTag=$TAG
helm template airflow-rsync 304-airflow-rsync -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -

# 배포 = develop merge → CD 잡 (app set → sync → wait — 앞뒤 상태 확인 없음: readiness 가 곧 green)
argocd app set  airflow-rsync --helm-set-string imageTag=$TAG
argocd app sync airflow-rsync
argocd app wait airflow-rsync --health

# 2026-11-01 첫 설치: ConfigMap → 2초 뒤 Deployment → 시작 동기화 OK 2줄 · 재시작 0
# 교체(Recreate)는 30초 — PID 1 sh 가 SIGTERM 을 무시해 grace 30초 뒤 SIGKILL, 그 사이 변경은 새 파드의 첫 동기화가 맞춘다


# =====================================================
# 2. 배포 상태 확인
# =====================================================

argocd app get airflow-rsync --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = <해시 12자리>

# Sync Pod 가 원본 노드(ap)에 있고 READY 1/1(전 노드 동기화 성공)인지
kubectl -n data-layer get pod -l app=airflow-rsync -o wide

# 노드별 결과 (시작 줄에 source · interval · retry · debounce)
kubectl -n data-layer logs deploy/airflow-rsync --tail=20

→ OK 192.168.56.39 / OK 192.168.56.40


# =====================================================
# 3. 동작 확인 (원본에 파일을 만들었다 지운다)
# =====================================================

R=/data_layer_project/data_pipeline/data_layer_airflow
echo probe > $R/rsync-probe.txt; sleep 8
for n in s1 s2; do ssh root@$n "cat $R/rsync-probe.txt"; done      # probe 2줄
rm $R/rsync-probe.txt; sleep 8
for n in s1 s2; do ssh root@$n "ls $R/rsync-probe.txt" 2>&1; done  # 없음 2줄


# =====================================================
# 4. 운영
# =====================================================

# DAG 반영 = 원본(ap 모노레포 체크아웃)에 저장하면 끝 — 저장 = 배포
# values·스크립트 변경 = MR → merge → CD (checksum/script — ConfigMap 템플릿은 주석만 바꿔도 Recreate)
# READY 0/1(Argo Progressing) = 한 노드 이상 실패 → 로그의 FAIL <ip>, retrySeconds 마다 재시도해 복구되면 30초 안에 1/1

# [주의] helm install/upgrade/uninstall 금지 (Argo 앱)
# Argo 앱을 지워도 노드의 코드는 그대로, 동기화만 멈춘다 (PVC·훅 없음)
```



---

### 🔹 11. 305-api
- **data-layer-api 관리 화면 + REST API (Deployment 1개 · PVC 없음)**
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- replicas **1 고정** → DQ 적용이 매퍼 Pod 를 지우므로 동시 처리 방지 / `RollingUpdate` + preStop 10초 → 배포 중에도 화면 무중단 (→ `305-api/README.md`)
- **이미지** = 빌드 컨텍스트 `data_pipeline` 전체(공용 모듈 · 관리 화면 · processor 를 COPY), 태그 = COPY 입력 해시(`api-tag.sh`)
- **Healthy** = startupProbe(첫 Ready 전 DB `SELECT 1`) + readiness(`/health`) → CD 앞뒤 상태 확인 없음
- `hostAliases` → `global.ingressVip` 로 Grafana 이름 해석 (대시보드 목록을 서버사이드로 읽는다)

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 300-data-layer-base (공용 ConfigMap / Secret · DB 계정 Secret · 권한) · 303-postgres (collect_job)

# 2. Harbor 이미지 준비
# → MR CI 가 빌드 입력 해시로 빌드/Push (컨텍스트 data_pipeline — global.imageTag 를 쓰지 않는다)

# 3. 104-argocd 설치 + argocd/api.yaml 등록
# → 클러스터에 없을 때의 첫 설치 → 305-api/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 schema 필수 (해시 12자리) → 직접 넣는다
TAG=$(sh ../.gitlab/scripts/api-tag.sh ../data_pipeline/data_layer_api)
helm lint 305-api -f values.common.yaml --set-string imageTag=$TAG
helm template api 305-api -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -

# 배포 = develop merge → CD 잡 (app set → sync → wait — 앞뒤 상태 확인 없음: startupProbe 가 DB 를 본다)
argocd app set  api --helm-set-string imageTag=$TAG
argocd app sync api
argocd app wait api --health

# 2026-11-19 첫 설치: 시작 9초 만에 Ready · 재시작 0
# 롤링 리허설: preStop 이 없을 때 160번 중 3번 502 → preStop 10초 뒤 200번 중 0번


# =====================================================
# 2. 배포 상태 확인
# =====================================================

argocd app get api --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = <해시 12자리>

kubectl -n data-layer get deploy,svc,ing -l app=data-layer-api

→ Deployment 1/1 · Service :8090 · Ingress data-layer-api (192.168.0.240)

# hostAliases 확인
kubectl -n data-layer exec deploy/data-layer-api -- getent hosts data-layer-grafana

→ 192.168.0.240   data-layer-grafana

curl -s http://data-layer-api/health

→ {"status":"ok"}


# =====================================================
# 3. 운영
# =====================================================

# 코드 변경 = MR → merge → CD (빌드 입력이 바뀌면 새 태그 → 롤링, 화면 무중단)
# DQ 적용(/quality/apply, 최대 240초) 중에는 merge 하지 않는다 → 배포가 진행 중인 적용을 끊는다

# [주의] helm install/upgrade/uninstall 금지 (Argo 앱)
# Argo 앱을 지워도 데이터는 DB · RustFS 에 그대로 (PVC 없음)
```

---

### 🔹 12. 306-cdc
- **Kafka Connect(Debezium) CDC 워커 (Deployment · PVC 없음)**
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- replicas **2** · 노드당 1개(required anti-affinity) / `RollingUpdate` → 새 파드가 빈 노드에 먼저 뜨고, 그룹 합류 뒤 옛 파드가 내려간다 (→ `306-cdc/README.md`)
- **이미지** = `kafka-connect`(Debezium 3.5.2 / Kafka 4.2), 태그 = Dockerfile 하나의 해시(`cdc-tag.sh` — 같은 폴더의 커넥터 JSON 은 해시에 없다)
- **Healthy** = readiness `/health`(내부 토픽을 읽고 Connect 그룹에 합류한 뒤 200) → CD 앞뒤 상태 확인 없음
- Connect 상태는 **Kafka 내부 토픽 3종** — 커넥터 등록은 **관리 화면(305) 또는 REST API**

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 300-data-layer-base (공용 ConfigMap — KAFKA_BOOTSTRAP / KAFKA_CONNECT_URL) · 301-kafka (브로커)

# 2. Harbor 이미지 준비
# → MR CI 가 Dockerfile 해시로 빌드/Push (global.imageTag 를 쓰지 않는다)

# 3. 104-argocd 설치 + argocd/cdc.yaml 등록
# → 클러스터에 없을 때의 첫 설치 → 306-cdc/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 schema 필수 (해시 12자리) → 직접 넣는다
TAG=$(sh ../.gitlab/scripts/cdc-tag.sh ../data_pipeline/data_layer_debezium)
helm lint 306-cdc -f values.common.yaml --set-string imageTag=$TAG
helm template cdc 306-cdc -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -

# 배포 = develop merge → CD 잡 (app set → sync → wait — 앞뒤 상태 확인 없음: readiness /health 가 그룹 합류를 본다)
argocd app set  cdc --helm-set-string imageTag=$TAG
argocd app sync cdc
argocd app wait cdc --health

# 2026-11-19 첫 설치: 시작 뒤 11~19초에 Ready · 재시작 0
# 롤링 리허설: readiness 가 /connectors 일 때 합류 1.3초 전에 Ready → /health 로 바꾼 뒤 합류 → Ready → 옛 파드 종료 (25초)


# =====================================================
# 2. 배포 상태 확인
# =====================================================

argocd app get cdc --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = <해시 12자리>

kubectl -n data-layer get deploy,pod,svc -l app=cdc-connect -o wide

→ Worker 2개 2/2 Ready · 서로 다른 노드

kubectl -n data-layer exec deploy/cdc-connect -- curl -s localhost:8083/health

→ {"status":"healthy","message":"Worker has completed startup and is ready to handle requests."}

kubectl -n data-layer exec deploy/cdc-connect -- curl -s localhost:8083/connectors

→ [] : 아직 Connector 미등록


# =====================================================
# 3. Connect 내부 토픽 확인
# =====================================================

kubectl -n data-layer exec kafka-0 -- \
  /opt/kafka/bin/kafka-topics.sh \
  --bootstrap-server localhost:9092 \
  --list | grep connect-

→ connect-configs / connect-offsets / connect-status (RF 3 · compact — 첫 기동 때 Connect 가 만든다)


# =====================================================
# 4. 운영
# =====================================================

# 코드(Dockerfile) 변경 = MR → merge → CD (새 태그 → 롤링) / 커넥터 JSON 만 바뀐 커밋은 파이프라인이 돌지 않는다
# 브로커 표가 바뀌면 300 upgrade 후 kubectl -n data-layer rollout restart deploy/cdc-connect
# replicas 는 2 유지 → 3이면 롤링 때 새 파드가 갈 노드가 없어 멈춘다 (올리려면 strategy maxSurge 0 / maxUnavailable 1)

# [주의] helm install/upgrade/uninstall 금지 (Argo 앱)
# Argo 앱을 지워도 커넥터 설정·오프셋은 Kafka 내부 토픽에 그대로 (PVC 없음)
```


---


### 🔹 13. 307-pipeline
- **CDM 파이프라인 워커 (Deployment 13개 · PVC 없음)** — 매퍼 8 · 컨슈머 3(rdb / graph / warehouse) · 계보 1 · TCP 수집기 1
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- 매퍼·컨슈머·계보 = `RollingUpdate` → 새 파드가 컨슈머 그룹에 합류해 Ready 가 된 뒤 옛 파드가 내려간다 / TCP 수집기 = `Recreate`(hostNetwork, s1) → 교체 공백 약 3초 (→ `307-pipeline/README.md`)
- **이미지 6종**, 태그 = 이미지마다 Dockerfile 이 COPY 하는 입력만의 해시(`pipeline-tag.sh` — 공용 모듈을 고치면 그걸 쓰는 이미지만 다시 빌드·롤링)
- **Healthy** = readiness `/tmp/ready`(워커가 컨슈머 그룹에 합류하면 만든다 · TCP 수집기는 첫 DB 재조회) → CD 앞뒤 상태 확인 없음
- 매퍼는 `cdm.mapper/module` 라벨 → 305-api 의 DQ 적용(파드 삭제 → 재기동) 대상

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 300-data-layer-base (공용 ConfigMap / Secret) · 301-kafka (토픽) · 301-rustfs (config 버킷) · 301-hadoop (/warehouse) · 301-neo4j · 303-postgres

# 2. Schema Registry 에 DQ 규칙 등록 (매퍼는 기동 때 <raw 토픽>-value 규칙이 없으면 일부러 죽는다)
kubectl -n data-layer exec deploy/data-layer-api -- sh -c 'cd /app && python -m data_layer_api.register_data_quality_schemas'
# → RustFS schemas/raw/*.schema.json → SR (멱등) / subject 8개

# 3. Harbor 이미지 준비
# → MR CI 가 이미지 6종을 각자의 빌드 입력 해시로 빌드/Push (global.imageTag 를 쓰지 않는다)

# 4. 104-argocd 설치 + argocd/pipeline.yaml 등록
# → 클러스터에 없을 때의 첫 설치 → 307-pipeline/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTags 6개는 schema 필수 (해시 12자리) → 직접 넣는다
T=../.gitlab/scripts/pipeline-tag.sh; P=../data_pipeline
SETS="$(for x in cdm-mapper:data_layer_mappers cdm-consumer-rdb:cdm_consumer_rdb cdm-consumer-graph:cdm_consumer_graph cdm-consumer-warehouse:cdm_consumer_warehouse cdm-lineage-consumer:data_layer_lineage_consumer tcp-socket-collector:data_layer_tcp_socket; do echo "--set-string imageTags.${x%%:*}=$(sh $T $P/${x#*:})"; done)"
helm lint 307-pipeline -f values.common.yaml $SETS
helm template pipeline 307-pipeline -f values.common.yaml $SETS | kubectl apply --dry-run=server -f -

# 배포 = develop merge → CD 잡 (Harbor 에 6종 확인 → app set → sync → wait — 앞뒤 상태 확인 없음: readiness 가 그룹 합류를 본다)
argocd app set  pipeline $(echo "$SETS" | sed 's/--set-string/--helm-set-string/g')
argocd app sync pipeline
argocd app wait pipeline --health

# 2026-11-20 첫 설치: 시작 뒤 7~8초에 Ready(그룹 합류 + 프로브 5초) · 재시작 0 · 컨슈머 그룹 12개 Stable
# 롤링 리허설: 새 파드 합류(파티션 2개) → 9초에 Ready = 옛 파드 종료 시작 / TCP 수집기 공백 약 3초


# =====================================================
# 2. 배포 상태 확인
# =====================================================

argocd app get pipeline --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTags.* = <해시 12자리> 6개

kubectl -n data-layer get pod -l app=cdm-mapper -L cdm.mapper/module

→ 매퍼 8개 1/1 · MODULE 컬럼 = 모듈명 (305 DQ 적용 대상)

kubectl -n data-layer get deploy -l app.kubernetes.io/component=cdm-consumer
kubectl -n data-layer get deploy cdm-lineage-consumer

→ rdb / graph / warehouse · lineage 각 1/1

kubectl -n data-layer get pod -l app=tcp-socket-collector -o wide

→ NODE = s1 (tcpSocket.nodeNames) · hostNetwork → 장비는 그 노드 IP 로 보낸다


# =====================================================
# 3. 컨슈머 그룹 확인 (readiness = 그룹 합류)
# =====================================================

kubectl -n data-layer exec kafka-0 -- \
  /opt/kafka/bin/kafka-consumer-groups.sh \
  --bootstrap-server localhost:9092 \
  --describe --all-groups --state | grep cdm-

→ cdm-mapper-* 8개 · cdm-consumer-{rdb,graph,warehouse} · cdm-lineage = Stable / 멤버 1


# =====================================================
# 4. 운영
# =====================================================

# 코드 변경 = MR → merge → CD (바뀐 이미지만 새 태그 → 그 Deployment 만 롤링) / DAG·API 만 바뀐 커밋은 파이프라인이 돌지 않는다
# 처리 상태는 Kafka 컨슈머 그룹 Lag 으로 본다 → Grafana > Kafka > Consumer Group Lag (readiness 는 '소비 시작 준비'까지만 본다)
# 매퍼 DQ 규칙 변경 = 305 의 DQ 적용(/quality/apply) → SR 갱신 + 해당 매퍼 파드 재기동

# [주의] helm install/upgrade/uninstall 금지 (Argo 앱)
# Argo 앱을 지워도 진행 위치(컨슈머 그룹 오프셋)와 적재 데이터(DB / Neo4j / HDFS)는 그대로 (PVC 없음)
```

---


### 🔹 14. 308-spark

- **Spark on Kubernetes** → K8s가 리소스 관리 (Spark 클러스터 없음)
- **ArgoCD 관리 → develop merge 후 GitLab CD 가 배포 (`helm install/upgrade` 를 쓰지 않는다)**
- **Workbench 1개** → Spark Driver 역할 / **Executor는 Job 실행 시 Pod로 생성 후 종료**
- **Iceberg Catalog = PostgreSQL / 데이터 = HDFS**
- **순서 = sync-wave** → ConfigMap 2개(0) → Deployment(1) (→ `308-spark/README.md`)
- **Healthy** = initContainer `prepare`(설정 생성 → 카탈로그 / HDFS 확인) 통과 → 프로브도 CD 앞뒤 상태 확인도 없음
- 배포로 파드가 바뀔 때 도는 Job 은 최대 30분 기다린다 (preStop)
- **PySpark 코드는 hostPath + rsync로 노드 간 공유** → 코드만 바뀐 커밋엔 빌드·배포 없음

```bash
# =====================================================
# 0. 배포 전제
# =====================================================

# 1. 300-data-layer-base (Secret · executor 생성 권한) · 301-hadoop (/warehouse) · 303-postgres (iceberg_catalog)

# 2. 304-airflow-rsync → spark_jobs 폴더를 3노드에 맞춘다 (폴더가 없는 노드에는 파드가 뜨지 않는다)

# 3. Harbor 이미지 준비 (Workbench / Executor가 동일 이미지 사용)
# → MR CI 가 data_layer_spark 폴더 해시로 빌드/Push (global.imageTag 를 쓰지 않는다)

# 4. 104-argocd 설치 + argocd/spark.yaml 등록
# → 클러스터에 없을 때의 첫 설치 → 308-spark/README.md '첫 설치'


# =====================================================
# 1. 배포 (ArgoCD — 104-argocd 'CD 흐름')
# =====================================================

# imageTag 는 schema 필수 (해시 12자리) → 직접 넣는다
TAG=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_spark)
helm lint 308-spark -f values.common.yaml --set-string imageTag=$TAG
helm template spark 308-spark -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -

# 배포 = develop merge → CD 잡 (Harbor 확인 → app set → sync → wait)
argocd app set  spark --helm-set-string imageTag=$TAG
argocd app sync spark
argocd app wait spark --health


# =====================================================
# 2. 배포 상태 확인
# =====================================================

argocd app get spark --show-params

→ Sync Status = Synced / Health Status = Healthy / imageTag = <해시 12자리>

kubectl -n data-layer get deploy,pod \
  -l app=spark-workbench -o wide

→ Workbench 1/1 · nodeNames 중 하나에 배치 (Init:0/1 이면 prepare 가 확인 중)

kubectl -n data-layer logs deploy/spark-workbench -c prepare | tail -1

→ [prepare] OK


# =====================================================
# 3. 스모크 테스트
# =====================================================

# Spark → Iceberg Catalog → PostgreSQL / HDFS / Executor 확인 (prepare 는 Executor 를 띄우지 않는다)
kubectl -n data-layer exec deploy/spark-workbench -- \
  spark-submit /opt/spark/jobs/smoke.py 2>/dev/null | grep rows

→ rows = 10 (테스트 테이블에 쓰고 읽은 뒤 정리)

# Job 실행 중 Executor 생성 확인
kubectl -n data-layer get pod \
  -l spark-role=executor -w

→ 실행 중 Executor Pod 생성 → Job 종료 후 Pod 삭제


# =====================================================
# 4. 대화형 사용
# =====================================================

# Spark SQL
kubectl -n data-layer exec -it deploy/spark-workbench -- \
  spark-sql

# spark-sql> SHOW NAMESPACES IN cdm;

# PySpark
kubectl -n data-layer exec -it deploy/spark-workbench -- \
  pyspark

# 코드는 spark_jobs에 저장
# → 304-airflow-rsync가 각 Node로 동기화
# → 코드 변경 시 이미지 빌드 불필요

# Executor 크기는 Job별로 지정
# 예: Executor 4개 / 메모리 4GB
spark-submit \
  --conf spark.executor.instances=4 \
  --conf spark.executor.memory=4g \
  ...


# =====================================================
# 5. 운영
# =====================================================

# /opt/spark/jobs 가 비어 보이면 → 체크아웃이 spark_jobs 폴더를 지웠다 다시 만든 것 → 파드를 새로 띄운다
kubectl -n data-layer delete pod -l app=spark-workbench

# [주의] helm install/upgrade/uninstall 금지 (Argo 앱)
# Argo 앱을 지워도 테이블(PostgreSQL / HDFS)과 노드의 코드는 그대로 (PVC 없음)
```

---

### 🔹 15. 400-test-rdb

- **CDC 테스트용 RDB 4종** → Oracle / MSSQL / PostgreSQL / MySQL
- StatefulSet 4 / Service 4 / PVC 4
- 저장소: **local-path**
- 초기화 스크립트는 `files/`에서 관리
- 테스트 전용 → 공용 ConfigMap/Secret 사용하지 않음

```bash
# =====================================================
# 1. Helm 배포
# =====================================================

helm lint 400-test-rdb -f values.common.yaml
helm template test-rdb ./400-test-rdb -f values.common.yaml

helm install test-rdb ./400-test-rdb \
  -f values.common.yaml \
  -n data-layer \
  --timeout 20m

# ※ 첫 배포는 이미지 Pull + DB 초기화로 수 분 소요


# =====================================================
# 2. 배포 상태 확인
# =====================================================

helm -n data-layer status test-rdb
# → STATUS = deployed

kubectl -n data-layer get sts,pod,pvc,svc \
  -l app.kubernetes.io/component=test-rdb

# → DB 4종 1/1
# → PVC Bound
# → Service 4개


# =====================================================
# 3. CDC 초기화 확인
# =====================================================

# MSSQL
kubectl -n data-layer logs job/cdc-mssql-init
# → is_cdc_enabled=1

# Oracle
kubectl -n data-layer logs cdc-oracle-0 | grep '초기화 완료'
# → Debezium 계정 / LOGMINER / 보충 로깅 확인

# PostgreSQL
kubectl -n data-layer exec cdc-postgres-0 -- \
  psql -U cdc -d cdc -c '\dRp'
# → cdc_test_pub

# MySQL
kubectl -n data-layer exec cdc-mysql-0 -- \
  sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" \
  -e "SHOW GRANTS FOR cdc@\"%\""'
# → REPLICATION SLAVE / CLIENT


# =====================================================
# 4. 로컬 DB 접속
# =====================================================

kubectl -n data-layer port-forward svc/cdc-oracle 11521:1521
kubectl -n data-layer port-forward svc/cdc-mssql 11433:1433
kubectl -n data-layer port-forward svc/cdc-postgres 15432:5432
kubectl -n data-layer port-forward svc/cdc-mysql 13306:3306


# =====================================================
# [주의]
# =====================================================

# Oracle / PostgreSQL / MySQL 초기화
# → 빈 PVC에서 최초 1회만 수행
# → 초기 상태로 재생성하려면 PVC 삭제 후 재배포

# helm uninstall 시 PVC는 남음

# Oracle 메모리 부족 시
# → oracle.sgaTarget / pgaAggregateTarget 값을 낮춤
```


---
</br>

# 🧩 배포 전 필수 준비 사항

`Terraform`/`Helm` 이 모델링하지 못하는 **클러스터 밖 수동 단계**입니다. 빠지면 파드가 `Pending`/`CrashLoop` 에 걸리거나 **조용히 잘못 동작**합니다.

| 대상 | 먼저 해야 할 작업 | 담당 | 빠지면 |
|---|---|---|---|
| 노드 `/etc/hosts` | `data-layer-*` 이름 → Ingress VIP(`.240`) 1줄 등록 | Ansible `etc_hosts` (`bin/start_server_configuration.sh <경로> etc_hosts`) | 이미지 pull·Ingress 접속 전부 실패 |
| containerd | `data-layer-harbor:80` 을 insecure registry 로 신뢰 (`certs.d/data-layer-harbor:80/hosts.toml`) | Ansible `containerd` (`containerd_insecure_registries`) | 노드가 Harbor 에서 pull 불가 |
| BuildKit | `buildkitd` + Harbor 인증 파일 (`buildkit_registry_password` = `200-harbor/secrets.auto.tfvars` 의 `harbor_admin_password`) | Ansible `buildkitd` (`bin/start_buildkitd.sh`) | `build_and_push.sh` push 실패 |
| Longhorn (`100-base`) | open-iscsi / multipath / `/data/longhorn` | Ansible `longhorn_prereq` (`bin/start_longhorn.sh <경로> all`) | Longhorn 노드 `READY=False`, longhorn PVC Pending |
| `301-kafka` | `/data/kafka-broker` · `/data/kafka-controller` (root:root **2770**) | Ansible `kafka_prereq` (`bin/start_kafka_prereq.sh`) | 정적 Local PV 마운트 실패 → 브로커 기동 불가 |
| `301-hadoop` | `/data/hadoop-{zookeeper,journalnode,namenode,datanode}` (root:root **2770**) | Ansible `hadoop_prereq` (`bin/start_hadoop_prereq.sh`) | Local PV 마운트 실패 / DataNode chmod 실패 |
| `301-elasticsearch` | `/data/elasticsearch` (root:root **2770**), `vm.max_map_count ≥ 262144` | Ansible `elasticsearch_prereq` (`bin/start_elasticsearch_prereq.sh`) | Local PV 마운트 실패 / 부트스트랩 검사로 기동 거부 |
| `301-rustfs` | `/data/rustfs` (root:root **2770**) | Ansible `rustfs_prereq` (`bin/start_rustfs_prereq.sh`) | Local PV 마운트 실패 → 파드 기동 불가 |
| `304-airflow` · `308-spark` | 3노드에 `/data_layer_project/data_pipeline/data_layer_airflow` (root:root 0755 — ap 은 모노레포 체크아웃 그 자체, s1·s2 엔 부모 경로까지) | Ansible `airflow_repo_prereq` (`bin/start_airflow_repo_prereq.sh <경로> all`) | `hostPath.type: Directory` 라 경로 없는 노드에서 파드가 아예 안 뜬다 |
| `304-airflow-rsync` | 원본 노드(ap) `/root/.ssh/id_ed25519` + 대상 노드(s1/s2) `authorized_keys` + 위 디렉토리(대상에 부모 경로가 없으면 rsync 실패) | Ansible 선행작업 (`ssh root@s1` 비대화형 접속이 되면 충분) | Sync Pod `READY 0/1` (동기화 실패 노드 존재) |
| hostNetwork 포트 | 노드에서 유일해야 한다 → `ss -lnt` 로 설치 전 확인 | 엔지니어 | 포트 충돌로 파드 CrashLoop |
| 이미지 | `200-harbor` apply 뒤 `build_and_push.sh <TAG>` 27종 전부 (태그 = `global.imageTag` · `argocd/` 등록 차트는 MR CI 가 디렉토리 해시로 — 303 은 `<PG 버전>-<해시>`, 304 는 빌드 입력 3파일) | 엔지니어 (0단계 참조) | `ImagePullBackOff` |
| RustFS `config` 버킷 | 버킷은 `301-rustfs` PostSync Job 이 만들고, **설정 시드만** `mc pipe` 로 1회 주입 (`301-rustfs/README.md` '버킷') | 엔지니어 | 305/307 이 DQ 규칙·스키마를 못 읽는다 |
| 접속 PC `hosts` | `data-layer-*` 이름 → `192.168.0.240` | 엔지니어 | 브라우저 접속 불가 |

> hostNetwork 포트 목록 → Kafka `9092/9093/9094/9404`, Hadoop `8020/9870/8485/8480/8019/9866/9867/9864/2181/2888/3888/7000`, Elasticsearch `9200/9300`, Alloy `12345`, tcp-socket-collector(런타임 DB 값).

> 노드 디렉토리 권한이 **2770(setgid)** 인 이유 → `0770` 이면 kubelet 의 `fsGroup` 처리가 재실행마다 setgid 를 벗겨 다음 재기동 때 데이터 전체를 다시 chown 한다. Ansible `*_data_mode` 와 차트 값(예: hadoop `dfs.datanode.data.dir.perm=770`)은 한 쌍이다.

---
</br>

# 🏗️ Terraform 공통 설정 (versions.tf / providers.tf)

- 모든 스택(`100~200`)은 같은 `Terraform` 버전·같은 변수 관리 기준을 사용합니다.

## 1. Terraform / Provider

- `required_version = "1.15.8"` → CLI 버전 고정
- 범위 연산자(`>=`, `~>`) 금지 → 프로바이더·서드파티 차트 버전 전부 정확 고정
- **리소스가 없는 프로바이더는 선언하지 않는다**

| Provider | 사용 스택 | 용도 |
|---|---|---|
| `helm 3.2.0` | `100`, `101`, `102`, `103`, `104`, `200` | 서드파티 Helm Chart 설치 (local-path·Longhorn·MetalLB·ingress-nginx·CNPG·Argo CD·Harbor) |
| `kubernetes 2.38.0` | `102` | MetalLB CR (`IPAddressPool` / `L2Advertisement`) → `kubernetes_manifest` + `templatefile` |
| `time 0.14.2` | `104` | admin 비밀번호 변경 시각 고정 (`time_static`) → 해시가 안 바뀌면 upgrade 해도 admin 세션 유지 |
| `harbor 3.10.21` | `200` | Harbor REST API → `data-layer` 프로젝트 public 설정 |

> `300` 이후는 Terraform 이 아니라 **Helm 차트** 이므로 프로바이더 표에 없습니다.
> 클러스터 접속은 전 스택 공통 `kubeconfig_path`(`~/.kube/config`) 하나입니다.

---

## 2. 변수 / `Secret` 관리

- 환경마다 달라야 하는 값은 **`variables.tf` 에 `default` 를 두지 않고 `terraform.tfvars` 에서 강제**합니다 (누락 시 `plan` 에서 실패).

| 파일 | 용도 |
|---|---|
| `variables.tf` | 변수 타입 · 한 줄 `description` (다중 행 `<<-EOT` 금지) |
| `terraform.tfvars` | 환경별 실제 값 (차트 버전, VIP, 노드 이름, 경로) |
| `secrets.auto.tfvars` | `sensitive = true` 변수 주입 → **현재 `200-harbor` 만** (`harbor_admin_password`) |
| `secrets.auto.tfvars.example` | 변수명·형식만 제공 |

---

## 3. `terraform.tfvars` (현재 값)

```hcl
# 100-base
local_path_chart_version = "0.0.37"    # 기본 StorageClass
longhorn_chart_version   = "1.11.3"
longhorn_data_path       = "/data/longhorn"
longhorn_replica_count   = 2

# 101-metallb
metallb_chart_version = "0.16.1"        # frrk8s.enabled=false 필수 (L2 만 사용)

# 102-ingress
ingress_nginx_chart_version = "4.15.1"
ingress_vip      = "192.168.0.240"      # values.common.yaml global.ingressVip / Ansible ingress_vip 와 동일
postgres_vip     = "192.168.0.241"      # 303-postgres values externalIp 와 동일
ingress_replicas = 2

# 103-cnpg
cnpg_chart_version = "0.29.0"           # = 오퍼레이터 1.30.0

# 104-argocd
argocd_chart_version       = "10.10.1"            # = Argo CD v3.5.4 → CI 이미지 ARGOCD_VERSION 과 같은 커밋
namespace                  = "argocd"
argocd_host                = "data-layer-argocd"  # Ansible data_layer_vip_dns_names 와 같은 커밋
argocd_admin_password_hash = "$2a$10$..."          # bcrypt 해시 (sensitive) → argocd account bcrypt --password <비번>

# 200-harbor
harbor_chart_version = "1.18.4"         # = Harbor 2.14
harbor_host          = "data-layer-harbor"   # 이미지 이름 첫 마디 → 변경 시 Ansible/build_and_push.sh 와 같은 커밋
harbor_storage_class = "local-path"
harbor_node_name     = "s2"             # 컴포넌트 7종 + PVC 5종 전부 이 노드
```

---

## 4. `secrets.auto.tfvars`

```hcl
# 200-harbor
harbor_admin_password = "..."           # Ansible buildkit_registry_password 와 글자 그대로 같아야 한다
```

- ⚠ **이 저장소는 공개 전제** → `*.tfstate` · `*.auto.tfvars` 를 **일부러 gitignore 하지 않는다** (랩 자격증명, 운영자 결정)
- 실계정을 쓰는 순간 전제가 깨진다 → `.gitignore` 의 주석 4줄을 되살리고 자격증명 전량 교체
- `.terraform.lock.hcl` 은 커밋, `.terraform/` 은 무시

---

## 5. 핵심 원칙
- `variables.tf` = 정의 / `terraform.tfvars` = 값 / `secrets.auto.tfvars` = 민감 정보 / `default` = 없음
- `main.tf` 금지 → 파일 이름이 곧 목차 (`storage.tf`, `longhorn.tf`, `metallb-pool.tf`, `harbor-project.tf` …)
- `helm_release` values 는 인라인 `yamlencode()`
- 스택 간 값 전달은 `terraform output` 이 아니라 **같은 값을 같은 커밋에서** (아래 '같은 커밋' 표)

---
</br>

# 🌐 외부 접속 (MetalLB VIP + Ingress)
> HTTP 서비스는 `MetalLB VIP` 하나로 모이고 `ingress-nginx` 가 **Host 헤더**로 갈라 보냅니다.
> 접속 주소는 `http://<호스트명>` — **포트가 붙지 않고**, 노드가 죽어도 MetalLB 가 VIP 를 옮겨 주소가 그대로입니다.

## 접속 방식

```text
브라우저 → VIP 192.168.0.240:80 → ingress-nginx (replica 2) → Host 헤더로 분기 → 각 Service
```

| 서비스 | 접속 주소 | 노출 방식 | 스택 (정본) |
|---|---|---|---|
| Harbor | http://data-layer-harbor | Ingress (차트가 생성 — 예외) | `200-harbor` (`harbor_host`) |
| Argo CD | http://data-layer-argocd | Ingress (차트가 생성 — 예외) | `104-argocd` (`argocd_host`) |
| Kafka UI | http://data-layer-kafka-ui | Ingress | `301-kafka` (`global.hosts.kafkaUi`) |
| Prometheus | http://data-layer-prometheus | Ingress | `302-monitoring` (`global.hosts.prometheus`) |
| Grafana | http://data-layer-grafana | Ingress | `302-monitoring` (`global.hosts.grafana`) |
| Airflow | http://data-layer-airflow | Ingress | `304-airflow` (`global.hosts.airflow`) |
| Data API | http://data-layer-api | Ingress (`proxy-body-size` 50m · `proxy-read-timeout` 300) | `305-api` (`global.hosts.api`) |
| PostgreSQL | 192.168.0.241:5432 | **전용 MetalLB VIP** (`-external` LoadBalancer, primary 를 따라간다) | `303-postgres` (`externalIp`, 풀은 `102-ingress`) |
| Kafka | 노드 IP:9092 | **hostNetwork** (브로커가 광고하는 주소 = 노드 IP, Service 없음) | `301-kafka` (`global.kafka.brokers`) |
| HDFS | 노드 IP:8020 / Web UI :9870 (ap·s1) | **hostNetwork** | `301-hadoop` (`global.hadoop`) |
| Elasticsearch | 노드 IP:9200 | **hostNetwork** (+ 내부 ClusterIP) | `301-elasticsearch` |
| RustFS / Neo4j / Spark / CDC 소스 RDB | 내부 전용 | ClusterIP → 사람은 `kubectl port-forward` | `301-rustfs` · `301-neo4j` · `308-spark` · `400-test-rdb` |

### 📌 규칙
- **Ingress 오브젝트는 각 앱 차트가 소유**하고 `ingressClassName: {{ .Values.global.ingressClassName }}`(nginx) 를 반드시 명시 → 빠뜨리면 조용히 404 (예외: `200-harbor` · `104-argocd` 는 서드파티 차트가 Ingress 를 만든다)
- **경로가 아니라 호스트로 가른다** → 앱마다 base path 설정이 필요 없다
- **DB·Kafka·HDFS 같은 비-HTTP 는 Ingress 대상이 아니다** → Host 헤더가 없어 L7 을 못 탄다. NodePort 는 30000-32767 제약이라 표준 포트를 못 지켜 **VIP 또는 hostNetwork**
- **NodePort 를 되살리지 않는다** → 접속 경로가 둘로 갈라진다
- `externalTrafficPolicy: Local` 은 **인그레스 컨트롤러 Service 에만** → 클라이언트 IP 보존 + MetalLB L2 가 준비된 파드가 있는 노드에서만 VIP 광고
- 파드는 `data-layer-*` 이름을 못 푼다(CoreDNS 는 노드 `/etc/hosts` 를 안 본다) → 내부 호출은 ClusterIP DNS, 예외는 `305-api` 의 `hostAliases`(`global.ingressVip` 1줄 — Grafana 서버사이드 호출)

### 📌 변경 관리 (같은 커밋)
| 바꾸는 값 | 함께 가는 곳 |
|---|---|
| 호스트명 | `values.common.yaml` `global.hosts.*` · `200-harbor` `harbor_host` · `104-argocd` `argocd_host` · Ansible `data_layer_vip_dns_names` · 접속 PC hosts |
| Ingress VIP | `102-ingress` `ingress_vip` · `values.common.yaml` `global.ingressVip` · Ansible `ingress_vip` |
| PostgreSQL VIP | `102-ingress` `postgres_vip` · `303-postgres` `externalIp` |
| 레지스트리 이름 | `global.harborRegistry`(`data-layer-harbor:80`) · 200 `harbor_host`/`externalURL` · Ansible `containerd_insecure_registries`/`buildkit_registry` · `build_and_push.sh` `REGISTRY` |

### ⚠️ 호스트명 작성 규칙 (RFC 1123)
- ✅ `data-layer-harbor`, `data-layer-api` → 영문/숫자/하이픈만
- ❌ `data_layer_harbor` → 밑줄은 DNS 라벨 불가. 레지스트리는 이미지 참조로 파싱조차 안 된다
- ❌ `data-layer-harbor.local` → `.local` 은 mDNS 예약 도메인(RFC 6762) → `systemd-resolved` 가 가로챈다
- 레지스트리 이름의 **`:80` 은 생략 불가** → 첫 마디에 `.`/`:` 이 없으면 Docker Hub 네임스페이스로 정규화된다

---
</br>

# 💾 쿠버네티스 스토리지 구성

> 기준: **누가 복제를 책임지는가?**
> - 앱이 스스로 복제 → 정적 Local PV 또는 `local-path`
> - 앱이 복제하지 못하는 단일 인스턴스 → `longhorn` (복제 2)

| StorageClass | 대상 | 이유 |
|---|---|---|
| `kafka-local` / `hadoop-local` / `elasticsearch-local` (정적 Local PV, no-provisioner, Retain) | `301-kafka` · `301-hadoop` · `301-elasticsearch` | hostNetwork + 노드에 박힌 인프라. 장애는 Kafka RF3 / HDFS 블록 복제 3 / ES replica 가 막는다. `claimRef` 로 PVC ↔ 노드가 고정된다 |
| `rustfs-local` (정적 Local PV, 위와 같은 형식) | `301-rustfs` | 장애는 EC 2+1(노드 1대까지)이 막는다. hostNetwork 가 아니라 파드 네트워크 — 클라이언트가 Service 하나로만 붙는다 |
| `local-path` (**기본 StorageClass**) | `303-postgres` | 복제는 CNPG 스트리밍 리플리케이션(앱 레벨). longhorn 을 겹치면 2×2 = 4중 복제 |
| `local-path` | `200-harbor` PVC 5종 | 컴포넌트 전부 한 노드(`harbor_node_name`) 고정이라 이동할 일이 없다. 이미지 백업은 RustFS `harbor-backup` 버킷의 tar(`data_pipeline/scripts/harbor_backup.sh`) |
| `local-path` | `400-test-rdb` 4종 | 매일 `cdc_seed_loader` DAG 이 다시 채우는 테스트 데이터. Oracle 데이터파일 2중 복제는 디스크 낭비 |
| `longhorn` (복제 2) | `301-neo4j` · `302-monitoring`(prometheus·grafana) | 자체 복제가 없는 단일 인스턴스 → 노드 장애 시 다른 노드에서 같은 볼륨을 붙여 재기동 |
| 없음 (hostPath 읽기 전용) | `304-airflow` · `308-spark` 코드 | 노드 로컬 디렉토리를 `304-airflow-rsync` 가 3노드에 맞춘다 |

## 📌 Longhorn 페일오버 조건 (`301-neo4j` · `302`)
- `100-base` 의 `nodeDownPodDeletionPolicy: delete-both-statefulset-and-deployment-pod` → 죽은 노드의 파드를 강제 삭제 (지우면 파드가 `Terminating` 에 영원히 걸린다)
- 차트 values `tolerationSeconds`(60 — `301-neo4j`) → 노드 장애 감지 후 퇴거 대기
- 옮겨 갈 노드에 Longhorn instance-manager 가 떠 있을 것 → 2 vCPU 노드는 CPU request 부족이면 **조용히** 안 뜬다
- Deployment 가 RWO PVC 를 쓰면 `strategy: Recreate` → RollingUpdate 는 Multi-Attach 로 죽는다
- 검증·판정·복구 절차 → `301-neo4j/RUNBOOK.md`

## ⚠️ 주의사항
- PVC 의 `storageClassName` 은 생성 후 변경 불가 → 스토리지 타입은 **최초 배포 전에 결정**
- `helm uninstall` 결과는 차트마다 다르다 → **README '주의' 를 먼저 읽는다**

| 결과 | 차트 |
|---|---|
| 네임스페이스째 삭제 (301~400 전부) | `300-data-layer-base` |
| `helm uninstall` 대상 아님 — Argo 앱을 지워도 Cluster(`Delete=false`·`Prune=false`)가 남는다. `kubectl delete cluster` 는 PVC 까지 지워 **데이터 소실**(local-path reclaim Delete, 백업 없음) | `303-postgres` (처음부터 Argo 로 설치 — helm 릴리스 없음) |
| PVC 잔존 → **재설치 전에 PVC 삭제 필수** (pv-protection 이 Retain PV 를 붙잡는다 — 디스크 데이터는 그대로) | `301-hadoop` · `301-elasticsearch` (Argo 앱이지만 이관 전 helm 릴리스 기록이 남아 있다) |
| `helm uninstall` 대상 아님 — Argo 앱 삭제 시 PV·StorageClass(`Delete=false`)와 PVC 가 남아 재설치 때 그대로 붙는다 | `301-kafka` · `301-rustfs` (처음부터 Argo 로 설치 — helm 릴리스 없음) |
| `helm uninstall` 대상 아님 — Argo 앱을 지워도 PVC(`Delete=false`)가 남아 다시 sync 하면 같은 볼륨에 붙는다. `kubectl delete pvc` 는 **데이터 소실**(longhorn reclaim Delete) | `301-neo4j` · `302-monitoring` (처음부터 Argo 로 설치 — helm 릴리스 없음) |
| PVC 잔존 (초기화하려면 삭제) | `400-test-rdb` |
| `helm uninstall` 대상 아님 — Argo 앱을 지워도 PVC 가 없어 메타DB(303)·로그(RustFS)·코드(hostPath)는 그대로 (초기화 Job 은 훅이라 남을 수 있다) | `304-airflow` (처음부터 Argo 로 설치 — helm 릴리스 없음) |
| `helm uninstall` 대상 아님 — Argo 앱을 지워도 노드의 코드는 그대로, 동기화만 멈춘다 (PVC·훅 없음) | `304-airflow-rsync` (처음부터 Argo 로 설치 — helm 릴리스 없음) |
| `helm uninstall` 대상 아님 — Argo 앱을 지워도 PVC 가 없어 데이터는 DB(303)·RustFS 에 그대로, 화면·API 만 내려간다 (훅 없음) | `305-api` (처음부터 Argo 로 설치 — helm 릴리스 없음) |
| `helm uninstall` 대상 아님 — Argo 앱을 지워도 PVC 가 없어 커넥터 설정·오프셋은 Kafka 내부 토픽에 그대로, 다시 설치하면 같은 커넥터가 이어서 돈다 (훅 없음) | `306-cdc` (처음부터 Argo 로 설치 — helm 릴리스 없음) |
| `helm uninstall` 대상 아님 — Argo 앱을 지워도 PVC 가 없어 진행 위치(컨슈머 그룹 오프셋)는 Kafka 에, 적재 데이터는 DB·Neo4j·HDFS 에 그대로, 다시 설치하면 오프셋부터 이어서 처리한다 (훅 없음) | `307-pipeline` (처음부터 Argo 로 설치 — helm 릴리스 없음) |
| `helm uninstall` 대상 아님 — Argo 앱을 지워도 PVC 가 없어 테이블(303·HDFS)과 노드의 잡 코드는 그대로, 작업 창구만 사라진다 (훅 없음) | `308-spark` (처음부터 Argo 로 설치 — helm 릴리스 없음) |

---
</br>

# 📚 운영 노트

---

## 🔹 DAG/코드는 이미지에 없다 → hostPath + rsync (`304-airflow` · `304-airflow-rsync` · `308-spark`)

```bash
# DAG 수정 → 원본(ap 의 모노레포 체크아웃)에서 편집하면 끝. 재빌드·배포 없음
vi /data_layer_project/data_pipeline/data_layer_airflow/dags/collector_dag.py
#  → 304-airflow-rsync Sync Pod 가 inotify 로 감지 → debounce 5s → s1/s2 에 rsync (실패하면 30s 마다 재시도)
#  → dag-processor 가 30s 주기로 재스캔
#  → 30분 주기 전체 동기화가 놓친 이벤트·노드 복귀를 보완

# 수동 동기화가 필요할 때 (Ansible 저장소에서)
bin/start_airflow_repo_prereq.sh <Ansible 절대경로> sync

# 동기화 상태 → READY 0/1 이면 실패 노드가 있다
kubectl -n data-layer get pod -l app=airflow-rsync
```
- `304-airflow` 는 `repo.hostPath`(`/data_layer_project/data_pipeline/data_layer_airflow`) 아래 `dags/collector/processor/publisher/utils` 를 `/opt/airflow/<이름>` 에 **읽기 전용** hostPath 로 마운트한다 (태스크 파드 원형 `airflow-pod-template` 도 동일)
- `308-spark` 는 같은 트리의 `spark_jobs` 를 `/opt/spark/jobs` 에 마운트 → 같은 rsync 가 맞춘다. 304 와 달리 **하위 폴더 자체**를 마운트하므로, git 이 그 폴더를 지웠다 다시 만들면(없는 커밋으로 checkout 했다 복귀) 떠 있던 파드에는 빈 폴더로 보인다 → 파드를 새로 띄운다
- 원본이 작업 중인 체크아웃이라 **저장 = 배포** → DAG 을 git 에 커밋하기 시작하면 이 체크아웃에서 다른 브랜치를 checkout 하는 것만으로 그 DAG 이 운영에 나간다 (merge 때는 code-sync 가 develop 으로 맞춘다)
- 이미지 재빌드 사유는 **빌드 입력 3파일(`Dockerfile`·`Dockerfile.dockerignore`·`requirements.txt`) 변경뿐** → 태그 = 그 3파일 해시(`airflow-tag.sh`), MR → merge 로 배포 (DAG 만 바뀐 커밋엔 파이프라인이 돌지 않는다)
- 민감 정보는 이미지가 아니라 Secret `airflow-env`(`AIRFLOW__*` + `AIRFLOW_VAR_*`/`AIRFLOW_CONN_*`) → `cdc_*` Connection 만 UI 등록
- 태스크 로그는 `301-rustfs` 의 `airflow-logs` 버킷 (`global.objstore.buckets.airflowLogs`, ILM 30일)
---

## 🔹 Airflow Task 는 Kubernetes 파드로 실행된다 (KubernetesExecutor)
- 태스크마다 파드가 생성되고, 성공하면 삭제된다 (예외: 장애 알림 `logwriterdetail` 은 `LocalExecutor` → scheduler 파드 안에서 실행)
- 실패한 파드는 남긴다(`DELETE_WORKER_PODS_ON_FAILURE=False`) → `kubectl logs` 로 원인 확인 후 수동 정리
- 태스크 파드는 **실행된 노드의 hostPath** 를 읽는다 → 3노드 코드가 같아야 한다(위 rsync)
- 초기화 Job `airflow-init` 은 Argo `Sync` 훅(wave 1) → `db migrate` 가 끝나야 코어 4종(wave 2)이 뜬다. helm 시절 post-* 훅의 "신규 설치 때 코어 CrashLoopBackOff" 는 사라졌다(2026-11-01 첫 설치 재시작 0)
---

## 🔹 노드 후보는 `nodeNames` + nodeAffinity 로 정한다 (nodeSelector 금지)

| 차트 | 값 | 현재 |
|---|---|---|
| `302-monitoring` | `prometheus.nodeNames` / `grafana.nodeNames` | s1 / s2 |
| `303-postgres` | `nodeNames` (+ required podAntiAffinity) | s1, s2 |
| `307-pipeline` | `tcpSocket.nodeNames` | s1 |
| `308-spark` | `nodeNames` (`jobs.hostPath` 가 후보 전부에 있어야 한다) | ap, s1, s2 |
| `304-airflow-rsync` | `source.nodeName` (원본·SSH 키가 hostPath) | ap |
| `301-kafka` · `301-hadoop` · `301-elasticsearch` · `301-rustfs` | `global.kafka.brokers` / `global.hadoop.*.nodeNames` / `nodeNames` → **ordinal ↔ 노드** 를 정적 PV `claimRef` 가 고정 | 3노드 (NameNode 는 ap·s1) |

- `global.nodes` 에 없는 이름은 **렌더 단계에서 실패**한다 → 노드 라벨링 없이 값만 고친다
- nodeSelector 예외는 둘 → `200-harbor`(`harbor_node_name` — PVC 5종이 local-path 라 어차피 고정) / `102-ingress` 의 ingress-nginx(LAN 노드 라벨 `data-layer.io/lan` — VIP 를 받을 수 있는 노드에만 떠야 한다)
- `tcp-socket-collector` 는 hostNetwork 라 **장비가 보내는 대상 IP = 파드가 뜬 노드 IP** → 후보를 둘 이상 주면 장비 쪽 대상 IP 가 전부를 커버해야 한다

```text
장비 → 192.168.56.39 (s1) → tcp-socket-collector (hostNetwork)
```

---

## 🔹 Node 장애가 발생해도 서비스 주소는 유지된다

```text
사용자
 ↓
VIP 192.168.0.240:80        ← MetalLB 가 살아 있는 LAN 노드로 옮긴다 (dev 는 LAN 노드가 ap 하나라 넘김 없음)
 ↓
ingress-nginx (LAN 노드에만 → 지금 ap 1개 / 운영은 replica 2 + 노드 분산)
 ↓  Host 헤더로 분기
Service → Pod
```

- 전환 주체가 클라이언트가 아니라 **MetalLB** → 사용자는 주소를 바꾸지도 기다리지도 않는다
- `externalTrafficPolicy: Local` → 준비된 컨트롤러 파드가 있는 노드만 VIP 를 광고 → 죽은 컨트롤러로 흐르는 구간이 없다
- 노드 `/etc/hosts` 는 두 계열 → **VIP 계열**(harbor·kafka-ui·airflow·api·grafana·prometheus — 1줄, 전환 주체 MetalLB) + **노드 IP 계열**(`data-layer-neo4j` — 노드당 1줄, 전환 주체 클라이언트). 한 이름을 두 계열에 동시에 넣지 않는다
- 스토리지 계층의 장애 대응은 위 '스토리지 구성' → 노드에 박힌 인프라(Kafka/HDFS/ES/RustFS)는 파드가 옮겨가지 **않고** 남은 복제본이 서비스를 잇는다, 단일 인스턴스(Neo4j/Prometheus/Grafana)는 Longhorn 볼륨과 함께 옮겨간다

| | NodePort (이전) | VIP + Ingress (현재) |
|---|---|---|
| 접속 주소 | `이름:30300` | `이름` |
| 이름 → 주소 | 노드 IP 3개 | VIP 1개 |
| 장애 전환 주체 | 클라이언트 (TCP 타임아웃 대기) | MetalLB (수 초) |
| 서비스 추가 시 | 노드마다 포트 증가 | 열리는 포트 그대로 (80) |

---

## 🔹 설치 순서는 번호, 삭제는 역순

### 설치
```text
100-base
 ↓
101 → 102        ← 101(CRD) 이 apply 돼 있어야 102 의 plan 이 통과한다
 ↓
103              ← CNPG 오퍼레이터. 303 첫 sync 의 전제 (helm template 은 CRD 를 검증하지 않는다)
 ↓
104              ← Argo CD. argocd/ 에 등록하는 차트(현재 301-elasticsearch · 301-hadoop · 301-kafka · 301-rustfs · 301-neo4j · 302-monitoring · 303-postgres · 304-airflow · 304-airflow-rsync · 305-api · 306-cdc · 307-pipeline · 308-spark)의 전제 → 토큰 발급 · Application 등록
 ↓
200              ← 여기까지 플랫폼 (Terraform) → 이미지 빌드/push (0단계)
 ↓
300              ← 여기부터 Helm. 네임스페이스·공용 ConfigMap/Secret (-n default)
 ↓
301 (hadoop / kafka / rustfs / elasticsearch / neo4j — 서로 독립, 순서 무관)
 ↓
302 → 303 → 304 (airflow · airflow-rsync) → 305 → 306 → 307 → 308
 ↓
400              ← 테스트 픽스처. 마지막이며 건너뛰어도 300번대는 동작한다
```

> 사이의 수동 단계 → RustFS `config` 시드(301-rustfs 뒤) · Debezium 커넥터 등록 + Airflow `cdc_*` 커넥션(306/400 뒤)

### 삭제
```text
400 → 308 → 307 → 306 → 305 → 304 → 303 → 302 → 301
 ↓
300              ← helm uninstall data-layer-base -n default → 네임스페이스째 삭제. 반드시 301~400 이 먼저
 ↓
200 → 104 → 103  ← Application 에 finalizer 가 없다 → 104 를 지워도 워크로드는 남는다
 ↓
102 → 101        ← 반드시 이 순서. MetalLB controller 가 살아 있어야 IPAddressPool 의 finalizer 가 풀린다
 ↓
100
```

- hook Job(`airflow-init` · `cdc-mssql-init`)은 release manifest 가 아니라 `helm uninstall` 이 지우지 않는다 → `kubectl delete job` 을 함께 (Argo 앱의 `kafka-topics` · `hadoop-dirs` · `rustfs-buckets` 는 PostSync 훅이라 성공하면 Argo 가 지운다)
- 정적 Local PV 차트 중 hadoop·elasticsearch 는 (helm uninstall 했다면) 재설치 전에 **PVC 를 먼저 삭제**, kafka·rustfs 는 앱을 지워도 PV·PVC 가 남아 그대로 다시 붙는다 → `Released` PV 는 `claimRef.uid` 만 patch 로 비운다 (neo4j 는 longhorn PVC 가 `Delete=false` 로 남는다)

---
</br>

## 📌 운영 규칙
- **모든 버전은 정확 고정** → 업그레이드는 버전 변경 커밋으로만 (새 버전은 registry.terraform.io / 차트 index.yaml 에서 실존 확인 후)
- **`terraform apply/destroy` · `helm install/upgrade/uninstall` 은 엔지니어가 수행** → 자동화는 `plan` / `fmt` / `validate` / `helm lint` / `helm template` / `--dry-run=server` 까지
- **`data-layer` 네임스페이스를 `kubectl` 로 직접 수정하지 않는다** → Helm 3-way merge 가 다음 `upgrade` 에서 되돌리거나 충돌시킨다. 값 변경은 values/템플릿 → `helm upgrade`. 예외는 문서화된 수동 단계뿐(RustFS `config` 시드, 커넥터/커넥션 등록, `--cascade=orphan` 재입양)
- **이미지 태그는 불변** → `imagePullPolicy: IfNotPresent` 라 재사용하면 롤아웃이 조용히 아무 일도 안 한다. `global.imageTag` 를 올릴 때는 이름 인자 없이 **26종 전부** push
- **접속 주소는 값이 아니라 파생값** → `KAFKA_BOOTSTRAP` · `COLLECTOR_DB_HOST` · `ICEBERG_WAREHOUSE` 등은 `_helpers.tpl` 이 `global` 원본(노드 표·clusterName·nameservice)에서 조립한다. 주소 문자열을 values 에 복사하지 않는다
- **공용 환경변수 값은 `values.common.yaml` 의 `global.env` 한 곳** → 300 템플릿은 키 이름 그대로 옮겨 담기만 하고 값을 적지 않는다. 값은 따옴표 문자열만, 조립 키·Secret 키는 둘 수 없다 (스키마가 막는다)
- **설정 ConfigMap 은 그것을 읽는 워크로드 차트가 소유** → 같은 릴리스면 `checksum/*` 어노테이션으로 `helm upgrade`(Argo 앱은 sync) 만으로 롤아웃, 다른 릴리스(300 의 `data-layer-env` 를 읽는 306 등)면 **사람이 재기동**
- **`argocd/` 에 등록된 차트(현재 `301-elasticsearch` · `301-hadoop` · `301-kafka` · `301-rustfs` · `301-neo4j` · `302-monitoring` · `303-postgres` · `304-airflow` · `304-airflow-rsync` · `305-api` · `306-cdc` · `307-pipeline` · `308-spark`)의 배포 주체는 GitLab CD** → `helm install/upgrade` 를 섞지 않고, 수동은 `argocd app set/sync`. 이미지 태그는 `global.imageTag` 가 아니라 디렉토리 해시(앱 파라미터 — kafka 는 이미지 4종이라 `imageTags.*` 4개, postgres 는 앞에 PG 버전, airflow·api 는 빌드 입력만의 해시, pipeline 은 이미지 6종이라 `imageTags.<이미지 이름>` 6개 — 각자의 빌드 입력만의 해시)
- **RollingUpdate StatefulSet(elasticsearch·hadoop·kafka·rustfs)** 은 CD 의 sync 만으로 한 대씩 재기동된다 → 다음 파드로 넘어가는 기준은 readinessProbe (ES green · HDFS 의 JN 동기화/NN HA/DN 블록 복제 · Kafka 클러스터 URP 0 + KRaft 쿼럼 Lag · RustFS 잠금·쓰기 쿼럼 + `minReadySeconds` 30). 시작 전·후 상태는 CD 잡이 검사한다 (`hdfs-green.sh` · `kafka-green.sh` · `rustfs-green.sh`)
- **`301-neo4j` 는 Recreate Deployment(단일 인스턴스)** → 이미지·파드 템플릿이 바뀐 sync 는 파드를 내렸다 올린다(짧은 중단). readiness 가 컨슈머 계정 쿼리(첫 Ready 전 `RETURN 1`)라 `argocd app wait --health` 가 곧 확인이다 → CD 잡에 앞뒤 상태 확인이 없다
- **`302-monitoring` 은 Recreate Deployment 2개(Prometheus·Grafana) + DaemonSet(Alloy)** → 이미지·설정이 바뀐 sync 는 Prometheus·Grafana 를 내렸다 올리고(짧은 중단), Alloy 는 노드 하나씩 바꾼다(readiness = 스크랩 경로 응답). ConfigMap 템플릿은 주석만 고쳐도 checksum 이 바뀌어 롤아웃된다. CD 잡에 앞뒤 상태 확인이 없고, 노드 선행은 Ansible `user_open_files`(inotify 512)
- **`303-postgres` 는 CNPG 오퍼레이터가 롤링** → replica 교체 → 따라잡은 replica 로 switchover → 옛 primary 교체(쓰기 중단 약 3초, 2026-10-28 실측). Argo 내장 헬스가 primary 제자리 재시작을 Degraded 로 보므로 `primaryUpdateMethod: switchover` 고정, 이미지와 `postgresql.parameters` 는 한 MR 에서 같이 바꾸지 않는다(웹훅 거부). CD 잡은 배포 뒤에만 `postgres-green.sh`
- **`304-airflow` 는 초기화 Job(Argo `Sync` 훅, wave 1)이 먼저** → `db migrate` 가 성공해야 코어 4종·Ingress(wave 2)를 적용하고 sync 마다 다시 돈다(할 일이 없으면 수 초, 실패하면 옛 파드 유지). api-server 는 RollingUpdate, scheduler·dag-processor·triggerer 는 Recreate(잠깐 스케줄 공백). readiness(HTTP · heartbeat · dag-processor startupProbe)가 곧 green이고, DAG 코드는 배포가 아니라 rsync 다
- **`304-airflow-rsync` 는 Recreate Deployment(Sync Pod 1개)** → 스크립트·이미지가 바뀐 sync 는 파드를 내렸다 올린다(교체 30초 — PID 1 `sh` 가 SIGTERM 을 무시). readiness = 전 노드 rsync 성공(실패하면 `retrySeconds` 30 마다 재시도)이라 `argocd app wait --health` 가 곧 확인 → CD 잡에 앞뒤 상태 확인이 없다. 원본은 ap 의 모노레포 체크아웃(저장 = 3노드 반영)
- **`305-api` 는 RollingUpdate Deployment(1개) + preStop 10초** → 이미지·템플릿이 바뀐 sync 는 새 파드가 Ready(startupProbe 의 첫 DB 확인 + `/health`)가 된 뒤에 옛 파드를 내린다. preStop 동안 Ingress 가 옛 파드를 빼서 화면이 끊기지 않는다(2026-11-19 리허설 200번 중 실패 0 — preStop 이 없을 땐 160번 중 3번 502). 새 파드가 안 뜨면 옛 파드가 계속 서비스하고 600초 뒤 Degraded → CD 실패. CD 잡에 앞뒤 상태 확인이 없다
- **`306-cdc` 는 RollingUpdate Deployment(워커 2개, 노드당 1개)** → 이미지·템플릿이 바뀐 sync 는 새 파드를 빈 노드에 먼저 띄우고, readiness `/health`(Connect 그룹 합류) 뒤에 옛 파드를 내린다(2026-11-19 25초). `/connectors` 는 합류 전에도 200 이라 readiness 로 쓰지 않는다 → CD 잡에 앞뒤 상태 확인이 없다. replicas 를 노드 수(3)로 올리면 롤링이 멈춘다(새 파드가 갈 노드가 없다)
- **`307-pipeline` 은 Deployment 13개(매퍼 8·컨슈머 3·계보 1 = RollingUpdate / TCP 수집기 1 = Recreate)** → 이미지(6종 중 입력이 바뀐 것만 새 태그)·템플릿이 바뀐 sync 는 새 파드가 컨슈머 그룹에 합류해 Ready(`/tmp/ready`)가 된 뒤 옛 파드를 내린다(2026-11-20 리허설 9초 — 옛 파드는 빈 토픽이면 배치 대기 60초를 마치고 빠진다). TCP 수집기는 옛 파드를 먼저 내려 수신 공백이 약 3초다 → CD 잡에 앞뒤 상태 확인이 없다. 매퍼는 Schema Registry 에 DQ 규칙이 있어야 뜬다(첫 설치 전 `register_data_quality_schemas`)
- **커밋** → `type(scope): subject`, 한국어 명령형 50자, scope 는 스택 번호 ([COMMIT_CONVENTION.md](COMMIT_CONVENTION.md)). Terraform apply 뒤 tfstate 변경분도 같은 흐름에서 커밋
