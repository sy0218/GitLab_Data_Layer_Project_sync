"""CDM 워커 공용 코어.

최상위 .py → 전 워커 공통 (env / kafka_hook / models / objstore)
consumer/    → 컨슈머 3형제 공통 (소비 루프 / 전처리 레지스트리 / 헬퍼)
lineage/     → 매퍼 + 컨슈머 3형제 공통 (lineage-topic 발행)

Dockerfile 은 core/*.py 를 전 이미지에 넣고, 하위 폴더는 쓰는 이미지만 COPY 한다.
"""
