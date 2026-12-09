# Spec Delta

## ADDED Requirements

### Requirement: 배포의 API 설명서 닫기
배포용 compose는 앱 환경에 API 설명서 끄기(`API_DOCS_ENABLED: "false"`)를 치환 없는 리터럴로 MUST 적는다. 그래서 배포된 서버의 `/docs`, `/redoc`, `/openapi.json`은 404다. 이 값은 compose가 정하므로 배포 `.env`와 그 견본에 적지 않고, VM의 배포 `.env`를 고치지 않아도 배포하면 닫힌다. 앞단(Caddy)에는 설명서 경로를 따로 막는 설정을 두지 않는다.

#### Scenario: compose의 설명서 끄기
- **WHEN** 배포용 compose의 앱 환경을 읽으면
- **THEN** `API_DOCS_ENABLED`가 치환 없는 `"false"`다

#### Scenario: 견본에 없음
- **WHEN** `deploy/.env.example`의 키를 모으면
- **THEN** `API_DOCS_ENABLED`가 없다

#### Scenario: 배포된 서버의 설명서
- **WHEN** 배포 뒤 바깥에서 `https://<도메인>/docs`와 `https://<도메인>/openapi.json`을 열면
- **THEN** 둘 다 404다(사람 확인)
