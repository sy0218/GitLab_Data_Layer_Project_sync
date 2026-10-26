# 🔭 사용자 단위 open files 한도 (inotify)
- 한 사용자가 동시에 열 수 있는 inotify 인스턴스 수(`fs.inotify.max_user_instances`)를 커널 기본 128 에서 올린다.
- inotify 인스턴스도 fd 하나라 넘치면 `too many open files` — open_files 롤(nofile)과 같은 종류의 한도라 바로 뒤에서 돈다.
- K8s 노드에서는 root 가 containerd-shim(컨테이너마다)·kubelet·컨트롤플레인으로 128 을 거의 다 써서, 302-monitoring 의 Alloy(cAdvisor)가 기동하지 못했다(ap 126/128, 2026-10-27).
- 값은 `group_vars/server_configuration.yml` 의 `inotify_max_user_instances` (롤은 범용, 인벤토리가 동작 결정)
---
<br>

## 🧩 main.yml
```yaml
# =====================================================
# [inotify 인스턴스 한도]
# - 사용자별로 생성할 수 있는 inotify 인스턴스 수를 설정
# - 런타임 값과 /etc/sysctl.d 설정 파일에 함께 적용
# - 재부팅 후에도 동일한 값이 유지되도록 영구 설정
#
# 왜: inotify 인스턴스도 fd 하나라 넘치면 "too many open files" → open_files(nofile)와 같은 종류의 한도
#   커널 기본 128 은 root 가 containerd-shim(컨테이너마다)·kubelet·컨트롤플레인으로 대부분을 쓴다
#   → 302 Alloy 의 cAdvisor 가 inotify_init 에 실패해 기동하지 못했다 (ap 126/128, 2026-10-27)
# =====================================================

# -----------------------------------------------------
# 1. inotify 인스턴스 한도 설정
# -----------------------------------------------------
# sysctl 모듈 자체가 멱등 → 값이 같으면 파일도 런타임 값도 건드리지 않는다 (changed=0)
#   sysctl_set → /proc/sys 런타임 값이 다를 때만 sysctl -w / reload → 파일이 바뀐 경우에만 sysctl -p
- name: "Set inotify instance limit"
  ansible.posix.sysctl:
    name: fs.inotify.max_user_instances
    value: "{{ inotify_max_user_instances }}"
    sysctl_file: /etc/sysctl.d/user_open_files.conf
    sysctl_set: true
    reload: true

# -----------------------------------------------------
# 2. 설정값 검증
# -----------------------------------------------------
- name: "Check inotify instance limit (runtime)"
  command: sysctl -n fs.inotify.max_user_instances
  register: inotify_runtime
  changed_when: false

- name: "Check inotify instance limit (file)"
  command: grep '^fs.inotify.max_user_instances=' /etc/sysctl.d/user_open_files.conf
  register: inotify_file
  changed_when: false

- name: "Assert inotify instance limit"
  assert:
    that:
      # 현재 커널 값 확인
      - inotify_runtime.stdout | int == inotify_max_user_instances | int
      # 영구 설정 파일의 값 확인
      - inotify_file.stdout == 'fs.inotify.max_user_instances=' ~ inotify_max_user_instances
    success_msg: "Good!.. | fs.inotify.max_user_instances = {{ inotify_runtime.stdout }}"
    fail_msg: "ERROR!.. | fs.inotify.max_user_instances = {{ inotify_runtime.stdout }} (기대값 {{ inotify_max_user_instances }})"
```
---
<br>

## 📌 group_vars 예시
```yaml
# =======================================
# 사용자 단위 open files 한도 (inotify)
# =======================================
# 한 사용자가 열 수 있는 inotify 인스턴스 수 (커널 기본 128)
# → root 가 컨테이너 수만큼 쓴다 (ap 126/128 에서 302 Alloy 기동 실패, 2026-10-27)
inotify_max_user_instances: 512
```
---
<br>

## 🛠 작업 내용
### 1️⃣ inotify 인스턴스 한도 설정 (멱등성 핵심)
- `ansible.posix.sysctl` 하나로 **영구 등록 + 즉시 적용**을 함께 한다 — `/etc/sysctl.d/user_open_files.conf` 에 `이름=값` 한 줄을 쓰고(`sysctl_file`), `/proc/sys` 런타임 값도 맞춘다(`sysctl_set`).
- 모듈 자체가 멱등 — 파일 줄이 이미 같으면 쓰지 않고, 런타임 값이 이미 같으면 `sysctl -w` 를 하지 않으며, 파일이 안 바뀌었으면 `reload`(`sysctl -p`)도 하지 않는다 → 재실행 시 **changed=0**.
- 설정 파일을 롤 이름으로 따로 둔다 — k8s_prereq 의 `k8s.conf` 와 섞이지 않아 어느 롤이 넣은 값인지 바로 보인다. 같은 키를 설정하는 다른 파일은 없다(3노드 확인).
- `ansible.posix` 컬렉션은 `bin/ansible_setup.sh` 의 apt `ansible` 패키지에 들어 있다 → k8s 플레이북보다 먼저 도는 이 플레이북에서도 쓸 수 있다.
- 512 = 현재 사용량(ap 126)의 4배. 상한일 뿐이라 쓰지 않는 몫은 메모리를 차지하지 않는다. watch 한도(`max_user_watches`)는 사용량이 한도의 1% 미만이라 건드리지 않는다.
---
### 2️⃣ 설정값 검증
- 런타임 값(`sysctl -n`)과 **재부팅 뒤에도 남는 파일**(`grep`) 둘 다 확인한다 — 파일만 맞고 런타임이 128 이거나, 런타임만 손으로 바꾼 상태(재부팅하면 되돌아감)를 둘 다 잡는다.
- 파일 줄은 sysctl 모듈이 공백 없이 `이름=값` 으로 쓰므로 글자 그대로 비교한다.
- ⚠️ assert 조건 안에는 `{{ }}` 를 쓰지 않는다(변수를 그대로 비교) — 하우스 규칙.
---
<br>

## ✅ 실행 결과 예시
```bash
TASK [Assert inotify instance limit]
ok: [ap] => {
    "msg": "Good!.. | fs.inotify.max_user_instances = 512"
}
```
