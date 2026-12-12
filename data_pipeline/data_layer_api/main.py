# =============================================================================
# [Data Layer API]
# - collect_job 관리 / 데이터 저장소 조회 / Raw DQ 규칙 관리
# - 관리 UI 및 REST API 제공
# =============================================================================

import logging
from pathlib import Path

import uvicorn
from fastapi import APIRouter, Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from data_layer_api.routers import (
    cdc,
    jobs,
    kafka,
    mappers,
    migration,
    monitoring,
    objects,
    quality,
    realtime,
)
from data_layer_api.security import require_api_key
from data_layer_api.settings import settings

app = FastAPI(title="Data Layer API", version="0.1.0")

# ---------------------------------------------------------
# /api/* API Key 인증
#   - 여기에 등록되는 모든 API는 API Key 인증이 필요합니다.
# ---------------------------------------------------------
api = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_api_key)],
)


# ---------------------------------------------------------
# include_router = 자식 라우터의 라우트를 복사해 합치는 함수
# ---------------------------------------------------------
# jobs       = Airflow 배치 수집 잡(collect_job 테이블) CRUD
# realtime   = TCP socket 푸시 소스 CRUD + 컬렉터 상태 조회
# cdc        = Debezium 커넥터 등록/수정/삭제 + Kafka Connect 상태 조회
# mappers    = 매퍼 엔진 ON/OFF (매퍼 Deployment replicas 0 / 1) + 파드 상태 조회
# migration  = 평문 비밀번호 암호화(encrypt-passwords)
# kafak      = 토픽 목록/상세 조회. 읽기 전용
# quality    = Raw DQ 규칙(JSON Schema) 조회/편집 + apply(SR 등록 후 해당 매퍼 파드 재시작)
# objects    = MinIO config 버킷 브라우저 + 토픽 YAML 생성/수정
# monitoring = Grafana 대시보드 목록. UI 임베드용
# ---------------------------------------------------------
api.include_router(jobs.router)
api.include_router(realtime.router)
api.include_router(cdc.router)
api.include_router(mappers.router)
api.include_router(migration.router)
api.include_router(kafka.router)
api.include_router(quality.router)
api.include_router(objects.router)
api.include_router(monitoring.router)


# /api 라우터를 실제 앱(FastAPI 인스턴스) 에 등록
app.include_router(api)

# ---------------------------------------------------------
# [헬스체크 엔드포인트]
#   - 인증 없이 상태 확인
# ---------------------------------------------------------
@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------
# 관리 UI (웹 화면) 서빙
#   - 이 서버는 API 와 웹 화면을 한 프로세스에서 같이 제공한다.
#   - 화면 파일(index.html, *.js)은 이미지 빌드 시 /app/static 으로 복사됨.
# ---------------------------------------------------------
_static_dir = Path(settings.data_layer_static_dir)

if _static_dir.is_dir():
    # 폴더가 있으면 "/" 로 접속 시 index.html 을 보여준다.
    #   - html=True: "/" 요청을 index.html 로 자동 연결
    app.mount(
        "/",
        StaticFiles(directory=_static_dir, html=True),
        name="ui",
    )
else:
    # 폴더가 없으면 화면은 포기하고 API 만 켠다 (서버 전체가 죽으면 안 됨).
    logging.getLogger(__name__).warning(
        "관리 화면 디렉토리 없음 → API 만 기동합니다: %s",
        _static_dir,
    )


# ---------------------------------------------------------
# [Uvicorn 으로 API 서버 기동]
#   - host="0.0.0.0" = 모든 네트워크 인터페이스에서 리스닝
# ---------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=settings.data_layer_api_port,
    )
