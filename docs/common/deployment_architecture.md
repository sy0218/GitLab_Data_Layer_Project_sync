# 🏗️ 프로젝트 구조 및 구축 + 배포 가이드

> **`Ansible` → `Terraform` → `Image Build & Push` → `Helm / Argo CD`**
> 온프레미스 `Kubernetes` 기반 `Data Layer` 플랫폼 구축 및 `GitLab` `CI/CD` 배포 구조입니다.

---
</br>

## 1️⃣ 프로젝트 구조

```
┌ CI/CD ───────── .gitlab-ci.yml + .gitlab/
│   MR 열림        [lint → 이미지 빌드(BuildKit) ──▶ Harbor 에 push]
│   develop merge  [Argo CD 배포 → 서버 코드 동기화 → 알림]
│
├ 애플리케이션 ── data_pipeline/
│   Python 워커 (수집 3경로 / 매퍼 / 컨슈머 / 계보 / 관리 API) + 워크로드 이미지 Dockerfile ──▶ Harbor
│
├ 클러스터 ────── Infrastructure-as-Code-Terraform.kubernetes/
│   300~400  Helm 차트     워크로드   Argo CD     [Kafka / HDFS / RustFS / Neo4j / Elasticsearch / PostgreSQL / 모니터링 / Airflow / Airflow 코드 동기화 / API / CDC / 파이프라인 / Spark]
│                                    helm 직접   [공용 base / 테스트 RDB]
│   100~200  Terraform     플랫폼                [Longhorn / MetalLB / ingress-nginx / CNPG / Argo CD / Harbor]
│
└ 노드 ────────── Infrastructure-as-Code-Ansible/
    OS 설정 → kubeadm + containerd + Cilium → Terraform / Helm / BuildKit 설치 → Longhorn 준비 | 로컬 PV 디렉토리 | /etc/hosts | DAG hostPath
    ap 192.168.56.38 (control-plane) / s1 192.168.56.39 / s2 192.168.56.40      Ubuntu 24.04
```

---
</br>

## 2️⃣ 저장소 3개 역할

| 저장소 | 도구 | 역할 | 완료 기준 |
|---|---|---|---|
| `Infrastructure-as-Code-Ansible` | `Ansible` | **노드/OS/K8s + 배포 전제조건 준비** | Node `Ready` |
| `Infrastructure-as-Code-Terraform.kubernetes` | `Terraform` → `100~200` | **플랫폼 배포** (Longhorn / MetalLB / ingress-nginx / CNPG / Argo CD / Harbor) | `terraform apply` 완료 |
| `Infrastructure-as-Code-Terraform.kubernetes` | `Helm` → `300` / `400` | **공용 base / 테스트 RDB 배포** | 파드 `Ready` |
| `Infrastructure-as-Code-Terraform.kubernetes` | `Helm` + `Argo CD` → `301~308` | **데이터 스토어 / 모니터링 / Airflow 배포 / API / CDC / 파이프라인 / Spark** (develop merge 후 GitLab CD 가 sync) | 앱 `Synced` / `Healthy` |
| `data_pipeline` | `Python` / `Dockerfile` | **애플리케이션 개발/이미지 빌드** | Harbor Push 완료 (`301~308` 이미지는 MR CI 가 push) |


---

### 의존 관계

```text
Ansible
  ↓
노드/OS/K8s + 배포 전제조건 준비
  ↓
Terraform
  ↓
플랫폼 구성 (Longhorn / MetalLB / ingress-nginx / CNPG / Argo CD / Harbor)
  ↓
data_pipeline
  ↓
이미지 빌드 → Harbor Push
  ↓
Helm + Argo CD
  ↓
Data Layer 워크로드 배포
```

- `Ansible` → `Terraform` → 이미지 Push → `Helm` / `Argo CD` 단방향 의존 → 앞 단계 결과물이 다음 단계의 전제조건
- 번호 = 적용 순서 (`300` Helm → `301~308` Argo CD → `400` Helm)
- `argocd/` 등록 차트는 MR CI 가 이미지 Push → develop merge 후 GitLab CD 가 sync
- 인프라/애플리케이션 설정은 values/ConfigMap → **설정 값/민감 값 중앙화**
  - 예외: `argocd/` 차트 이미지 태그는 → CD 가 Argo 파라미터로 주입
- 파이프라인 설정은 **RustFS `config` 버킷**에서 관리


---
</br>

## 3️⃣ 구축 순서 (End-to-End)

```text
1. Ansible → 노드 + OS + K8s + 배포 전제조건 준비 (Configuration)
   ↓
2. Terraform → 기본 인프라 + Argo CD + Harbor 구성 (Provisioning)
   ↓
3. Build & Push → 이미지 빌드 → Harbor Push
   ↓
4. Helm + Argo CD → Data Layer 전체 워크로드 배포
```

---

### 단계별 핵심
| 단계 | 담당 | 핵심 작업 |
|---|---|---|
| 1 | **Ansible** | 노드 설정 + K8s + 배포 도구(Terraform / Helm / BuildKit) + Local PV 디렉토리 등 사전 준비 |
| 2 | **Terraform** | `100~200` 플랫폼 인프라(Longhorn / MetalLB / ingress-nginx / CNPG) + Argo CD + Harbor 배포 |
| 3 | **Build Script** + **GitLab CI** | 이미지 빌드 → Harbor Push (`argocd/` 차트 이미지는 MR CI 가 Push) |
| 4 | **Helm** + **Argo CD** | `300` Helm → `301~308` Argo CD → `400` Helm 순서로 워크로드 배포 |

---

### 수동 작업
- `104-argocd` 배포 후 → CD 토큰 발급(GitLab 변수 `ARGOCD_AUTH_TOKEN`) / `argocd/` Application 등록
- `argocd/` 차트 첫 설치 → `argocd app set` / `sync` 손으로 1회 (이후 변경은 develop merge 시 GitLab CD)
- `301-rustfs` 배포 후 → `RustFS config` 버킷 `Seed`
- `306/400` 배포 후 → `Debezium Connector` / Airflow `cdc_*` Connection 등록

---

### 삭제
- 설치의 역순 → `400 → ... → 301` → `300` → `200 → 104 → 103 → 102 → 101 → 100`
  - Helm 차트 = `helm uninstall` / Argo 앱 = `argocd app delete` / 플랫폼 = `terraform destroy`
  - `300` 은 네임스페이스째 지우므로 반드시 `301~400` 먼저
- `[주의]` `kubectl delete application` 은 finalizer 가 없어 워크로드가 남는다
- `[주의]` 데이터 PVC 는 대부분 남는다 → 재설치 / 초기화 전 차트별 README '주의' 확인

> **핵심: `Ansible` → `Terraform` → `Image Push` → `Helm` + `Argo CD` 순서로 구축하고, 각 단계의 결과물이 다음 단계의 전제조건이 된다.**
>
> **구축 뒤 `argocd/` 차트 변경은 MR(빌드 → Push) → develop merge(GitLab CD 가 sync)로 배포한다.**


---