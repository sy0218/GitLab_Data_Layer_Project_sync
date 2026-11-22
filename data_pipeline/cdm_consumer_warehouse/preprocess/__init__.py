# =======================================================
# [웨어하우스 전처리 칸 패키지]
#   - import 부수효과로 모든 칸이 core.consumer.preprocess._REG 에 등록된다.
#   - 새 엔티티 추가 = qm_<entity>.py 파일 1개 작성 + 여기 import 한 줄 + config YAML 에 Iceberg 타겟 선언.
#   - 공용 헬퍼(_tz/_val)는 shared 에 있고, 매핑 로직은 항상 엔티티별 칸 안에서 처리한다.
# =======================================================
from __future__ import annotations
