"""CDM 파이프라인 단위 테스트 — 인프라(minio/kafka/pg) 없이 돈다.

실행 (레포 루트에서, 표준 라이브러리 unittest — 추가 의존성 없음):

    python3 -m unittest discover -s data_pipeline/tests -v

pytest 도 그대로 수집한다(unittest 호환):

    pytest data_pipeline/tests -v

대상: data_layer_mappers/transform.py(표준화 연산자 / 코드사전), data_layer_mappers/mapper.py(SourceMap
검증 / standardize / canonicalize), 실제 config/_codes.yaml + config/topics/*.yaml 골든 케이스,
objstore.raw_id_columns 역매핑 / 토픽끼리의 규칙(minio 는 스텁으로 대체),
store_mask 헤더(objstore.store_bits / mapper 헤더 생성과 전달 / consumer 헤더 필터와 DLQ 헤더 / rdb 한 배치),
테넌트 범위 설정 검증(entity 중복 / check_coverage ⊆ / RDB 등록 / graph 죽은 칸 → AST 로 읽어 pandas 불필요).
설치 안 된 외부 모듈(confluent_kafka / fastjsonschema / jsonschema / minio)은 스텁으로 대체한다.
"""
