#!/bin/sh
# ================================================================
# [HDFS GREEN 확인]
#   1) Zookeeper   = 전부 응답 + leader 1 + 나머지 follower
#   2) NameNode HA = Active 1대 + 나머지 Standby
#   3) DataNode    = Live 수 일치
#   4) HDFS 블록   = Missing 0 / UnderReplicated 0
#   5) SafeMode    = 비활성
#   6) JournalNode = 동기화 이상 징후 확인 (NameNodeInfo 기반)

# 입력: HDFS_GREEN_RETRIES
# ================================================================
set -u

jmx() { curl -sf -m 5 "http://$1/jmx?qry=Hadoop:service=NameNode,name=$2"; }
val() { grep -o "\"$1\" : [^,]*" | head -1 | sed 's/.* : //; s/"//g'; }
zk_mode() { printf srvr | nc -w 3 "${1%:*}" "${1##*:}" | sed -n 's/^Mode: //p'; }
prop() { echo "$CONF" | grep -o "<name>$1</name><value>[^<]*</value>" | sed 's/.*<value>//; s/<\/value>//'; }

# 주소·DataNode 수는 301-hadoop 렌더에서 꺼낸다 (IP·노드 표는 values.common.yaml 한 곳에만)
#   NameNode = dfs.namenode.http-address.<nameservice>.* 전부 / ZooKeeper = ha.zookeeper.quorum
#   DataNode 수 = DataNode PV 개수 (차트가 datanode.nodeNames 노드마다 PV 를 하나씩 만든다)
IAC="${CI_PROJECT_DIR}/Infrastructure-as-Code-Terraform.kubernetes"
CONF=$(helm template hadoop "${IAC}/301-hadoop" -f "${IAC}/values.common.yaml" --set-string imageTag=green-check \
  -s templates/hadoop-configmap.yaml -s templates/hadoop-persistentvolumes.yaml)
NS=$(prop dfs.nameservices)
NN_HTTP=$(prop "dfs.namenode.http-address.${NS}\.[^<]*")
ZK_ADDRS=$(prop ha.zookeeper.quorum | tr ',' ' ')
NNS=$(echo ${NN_HTTP} | wc -w)
ZKS=$(echo ${ZK_ADDRS} | wc -w)
EXPECTED_DN=$(echo "$CONF" | grep -c 'app.kubernetes.io/component: datanode')

check() {
  LEADER=0; FOLLOWER=0
  for zk in ${ZK_ADDRS}; do
    case "$(zk_mode "$zk")" in
      leader)   LEADER=$((LEADER + 1)) ;;
      follower) FOLLOWER=$((FOLLOWER + 1)) ;;
    esac
  done
  [ "$LEADER" -eq 1 ] && [ "$FOLLOWER" -eq $((ZKS - 1)) ] \
    || { echo "① ZooKeeper: leader=${LEADER} follower=${FOLLOWER}"; return 1; }

  ACTIVE=""; STANDBY=0
  for nn in ${NN_HTTP}; do
    case "$(jmx "$nn" FSNamesystem | val tag.HAState)" in
      active)  ACTIVE=$nn ;;
      standby) STANDBY=$((STANDBY + 1)) ;;
    esac
  done
  [ -n "$ACTIVE" ] && [ "$STANDBY" -eq $((NNS - 1)) ] \
    || { echo "② HA: active=${ACTIVE:-없음} standby=${STANDBY}"; return 1; }

  LIVE=$(jmx "$ACTIVE" FSNamesystemState | val NumLiveDataNodes)
  [ "$LIVE" = "$EXPECTED_DN" ] || { echo "③ DataNode live=${LIVE:-?} (기대 ${EXPECTED_DN})"; return 1; }

  FS=$(jmx "$ACTIVE" FSNamesystem)
  MISSING=$(echo "$FS" | val MissingBlocks)
  UNDER=$(echo "$FS" | val UnderReplicatedBlocks)
  [ "$MISSING" = 0 ] && [ "$UNDER" = 0 ] || { echo "④ 블록 missing=${MISSING:-?} under=${UNDER:-?}"; return 1; }

  INFO=$(jmx "$ACTIVE" NameNodeInfo)
  [ -z "$(echo "$INFO" | val Safemode)" ] || { echo "⑤ 세이프모드 켜짐"; return 1; }

  echo "$INFO" | grep -q 'Written txid' || { echo "⑥ JournalNode 상태를 못 읽음"; return 1; }
  if echo "$INFO" | grep -qE 'behind|never written|re-sync'; then
    echo "⑥ JournalNode 동기화 안 됨"; return 1
  fi

  echo "[hdfs] GREEN — zookeeper leader=${LEADER} follower=${FOLLOWER} / active=${ACTIVE} standby=${STANDBY} / datanode=${LIVE}"
}

i=1
while :; do
  check && exit 0
  [ "$i" -ge "$HDFS_GREEN_RETRIES" ] && break
  echo "[hdfs] NOT GREEN (${i}/${HDFS_GREEN_RETRIES}) → 10초 후 재시도"
  sleep 10; i=$((i + 1))
done
echo "[ERROR] HDFS 가 green 이 아니다" >&2
exit 1
