{{/*
노드 이름 → global.nodes 의 IP.
- hostNetwork 라 각 구성요소의 주소가 곧 노드 IP 다
- 표에 없는 이름은 렌더 단계에서 실패시킨다
*/}}
{{- define "hadoop.nodeIp" -}}
{{- $ip := "" -}}
{{- range .root.Values.global.nodes -}}{{- if eq .name $.name -}}{{- $ip = .ip -}}{{- end -}}{{- end -}}
{{- required (printf "global.nodes 에 노드 %q 가 없다" .name) $ip -}}
{{- end -}}


{{/*
global.hadoop.<comp>.nodeNames → "<ip>:<port>" 목록 (sep 로 연결).
ZooKeeper 쿼럼(",")·JournalNode qjournal(";")·NameNode 의 JournalNode 대기 루프(" ")가 쓴다.
*/}}
{{- define "hadoop.addrList" -}}
{{- $l := list -}}
{{- range (index .root.Values.global.hadoop .comp).nodeNames -}}
{{- $l = append $l (printf "%s:%d" (include "hadoop.nodeIp" (dict "root" $.root "name" .)) (int $.port)) -}}
{{- end -}}
{{- join .sep $l -}}
{{- end -}}
