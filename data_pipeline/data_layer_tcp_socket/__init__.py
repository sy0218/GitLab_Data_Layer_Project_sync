"""TCP 소켓 수집기 — 장비/게이트웨이가 밀어 넣는 스트림을 raw.* 토픽으로 발행.

Airflow 배치 수집(SFTP/PROCEDURE)과 같은 계층의 '수집기'지만 트리거가 반대다:

    배치 : @hourly DAG 가 파일을 끌어온다(pull)  → origin=airflow.sftp
    소켓 : 장비가 아무 때나 밀어 넣는다(push)     → origin=socket.tcp

토픽 / 메시지 키 / origin 헤더 규약이 배치 경로와 동일해서, 뒤쪽(mapper → consumer →
lineage)은 이 수집기가 붙어도 무변경으로 흐른다.
"""
