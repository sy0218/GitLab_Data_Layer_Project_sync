import os
from abc import ABC, abstractmethod

class Processor(ABC):
    processor_name = None

    # 입력은 항상 Collector 가 만든 '로컬 파일 경로', 출력은 발행 단위 dict 의 리스트다.
    # (튜플 리스트를 직접 받던 account 프로세서를 폐기하면서 계약을 여기로 좁혔다.)
    # ⚠ 제너레이터로 바꾸지 말 것 — collector_dag 가 len()/슬라이싱으로 결과를 검증하고
    #   KafkaPublisher.publish 도 len(data) 를 로깅한다.
    #
    # 없는 파일 처리·열기·임시 파일 정리는 포맷과 무관해 여기 한 벌만 둔다.
    # 구현체는 '열린 파일 → dict 리스트' 인 _read 만 채운다.
    def process(self, path: str) -> list[dict]:
        result = []
        if not os.path.exists(path):
            return result

        with open(path, "r", encoding="utf-8") as f:
            result = self._read(f)

        # 임시 다운로드 파일 리소스 정리
        if os.path.exists(path):
            os.remove(path)
        return result

    @abstractmethod
    def _read(self, f) -> list[dict]:
        pass
