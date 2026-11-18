import csv
from .base import Processor

class CsvToNdjsonProcessor(Processor):
    processor_name = "csv_to_ndjson"

    def _read(self, f) -> list[dict]:
        # CSV 파일을 읽어 NDJSON 레코드(헤더를 키로 하는 dict)들의 리스트로 변환.
        # 리스트의 각 dict = NDJSON 한 줄 = 발행 시 Kafka 메시지 1건.
        reader = csv.DictReader(f)   # 첫 줄(헤더)을 컬럼명으로 자동 사용, 콤마 구분
        return [dict(row) for row in reader]
