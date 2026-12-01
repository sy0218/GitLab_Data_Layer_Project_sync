from abc import ABC, abstractmethod

class Collector(ABC):
    # 모든 Collector 는 수집 결과를 '로컬 파일 경로(str)' 하나로만 돌려준다.
    # 반환 타입이 갈리면(과거: SFTP=경로 / PROCEDURE=list[tuple]) DAG 이 isinstance 로
    # 분기해야 하고, 프로세서도 수집 방식별로 따로 만들어야 한다.
    # ⚠ 타입 힌트에 강제력은 없다(이 저장소엔 타입체크 CI 가 없다).
    #   실제 방어선은 collector_dag 의 런타임 가드(os.path.exists)다.
    @abstractmethod
    def collect(self, config: dict) -> str:
        pass
