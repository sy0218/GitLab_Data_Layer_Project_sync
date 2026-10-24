# ===============================================
# [RustFS Object Storage]
# - RustFS 공식 이미지에 MinIO Client(mc)만 추가
# - mc는 pgsty/mc 사용 (업스트림 minio/mc 배포 중단 대응)
# - RustFS와 버킷 Job이 동일한 이미지/태그를 사용
# - 설정 / 스토리지 / 자격증명은 Helm에서 환경변수로 주입
# ===============================================
FROM pgsty/mc:RELEASE.2026-10-18T00-00-00Z AS mc

FROM rustfs/rustfs:1.0.3

# mc를 RustFS 이미지에 추가
COPY --from=mc /usr/bin/mc /usr/local/bin/mc

# 이미지 빌드 시 mc 실행 여부 검증
RUN mc --version
