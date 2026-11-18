"""config.password 저장/노출 정책 — CRUD 와 마이그레이션이 공유하는 단일 규칙."""

from typing import Any

from data_layer_api.crypto import cipher
from data_layer_api.schemas import PASSWORD_MASK


class PasswordPolicyError(ValueError):
    """클라이언트 입력이 정책에 안 맞음 → 라우터가 422 로 변환."""


def to_stored_config(
    config: dict[str, Any], existing: dict[str, Any] | None = None, key: str = "password"
) -> dict[str, Any]:
    """저장용 config — password 가 항상 암호문이도록 만든다.

    - 키 없음 / 빈 값     : 손대지 않음 (DAG 쪽도 falsy 는 복호화 없이 통과)
    - 문자열 아님          : 거부 (암호화할 수 없는 값을 평문으로 눕히지 않는다)
    - "***"              : 기존 값을 재사용 — 단, 그 값도 아래 암호화 규칙을 다시 통과시킨다
    - 이미 이 키의 암호문  : 그대로 (이중 암호화 방지)
    - 그 외 평문          : 암호화

    key 는 패스워드가 든 config 필드명이다. 수집 방식마다 이름이 다르다
    (배치/TCP 는 "password", CDC 커넥터 JSON 은 "database.password") — 정책은 하나로 두고
    필드명만 바꿔 쓴다.
    """
    stored = dict(config)
    password = stored.get(key)
    if password is None or password == "":
        return stored
    if not isinstance(password, str):
        raise PasswordPolicyError(f'config.{key} 는 문자열이어야 합니다 (예: "1234")')

    if password == PASSWORD_MASK:
        current = (existing or {}).get(key)
        if not isinstance(current, str) or not current:
            raise PasswordPolicyError(
                f"유지할 기존 패스워드가 없습니다 — '{PASSWORD_MASK}' 대신 실제 값을 보내세요"
            )
        password = current

    # 단일 출구 — 어떤 경로로 왔든 저장되는 값은 반드시 암호문.
    # (기존 값이 아직 평문인 row 를 수정할 때도 이 지점에서 암호화된다)
    stored[key] = password if cipher.is_encrypted(password) else cipher.encrypt(password)
    return stored


def to_masked_config(config: dict[str, Any] | None, key: str = "password") -> dict[str, Any]:
    """응답용 config — 평문도 암호문도 노출하지 않는다."""
    masked = dict(config or {})
    if masked.get(key):
        masked[key] = PASSWORD_MASK
    return masked


def to_plain_config(config: dict[str, Any], key: str = "password") -> dict[str, Any]:
    """외부로 실제 값을 넘겨야 할 때만 쓰는 복호화본 (CDC → Kafka Connect).

    to_stored_config 를 통과한 config 를 받는다는 전제다 — 아직 평문인 레거시 값은
    그대로 통과시킨다(복호화 실패를 오류로 올리면 기존 row 수정이 막힌다).
    """
    plain = dict(config)
    value = plain.get(key)
    if isinstance(value, str) and value and cipher.is_encrypted(value):
        plain[key] = cipher.decrypt(value)
    return plain
