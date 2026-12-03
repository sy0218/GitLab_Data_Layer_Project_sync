import json
from .base import Processor

class NdjsonToNdjsonProcessor(Processor):
    # ⚠ 타입 어노테이션 금지 — job_options.py 의 AST 스캐너가 ast.Assign 만 읽어서
    #   `processor_name: str = ...` 로 쓰면 등록 화면 드롭다운에서 조용히 사라진다.
    processor_name = "ndjson_to_ndjson"

    def _read(self, f) -> list[dict]:
        # NDJSON 파일을 읽어 dict 리스트로 변환.
        # 한 줄 = JSON 객체 1개 = 발행 시 Kafka 메시지 1건.
        # 키를 손대지 않는 게 이 프로세서의 존재 이유다 — 컬럼명은 Collector 가 이미
        # 확정했고, 그 이름이 config/topics/<토픽>.yaml 의 id_columns 와 맞물린다.
        result = []
        for line in f:
            line = line.strip()
            if line:   # 파일 끝 개행 등 빈 줄은 레코드가 아니다
                result.append(json.loads(line))
        return result
