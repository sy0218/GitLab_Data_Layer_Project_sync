from collector.sftp import SftpCollector
from collector.procedure import ProcedureCollector

class CollectorFactory:
    _collectors = {
        "SFTP": SftpCollector(),
        "PROCEDURE": ProcedureCollector()
    }

    @classmethod
    def get(cls, collector_type: str):
        if collector_type not in cls._collectors:
            raise ValueError(f"지원하지 않는 수집 타입입니다: {collector_type}")
        return cls._collectors[collector_type]
