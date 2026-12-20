# Spec Delta

## MODIFIED Requirements

### Requirement: 배포 환경 값
배포의 비밀과 설치마다 다른 값은 VM의 배포 `.env` 한 곳에 MUST 둔다. 저장소에는 비밀 값이 빈 견본(`deploy/.env.example`)만 둔다. DB 접속 주소와 임베딩 서버 주소는 compose가 compose 안 주소로 정하므로 `.env`에 적지 않는다(DB 주소는 DB 계정 값으로 만든다).

#### Scenario: 견본 키 집합
- **WHEN** `deploy/.env.example`의 키를 모으면
- **THEN** 키는 DB 계정 셋(`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`), 도메인(`DOMAIN`), 운영자 허용 IP 목록(`OPERATOR_ALLOWED_IPS`), 백업 버킷 이름(`BACKUP_BUCKET`), 외부 API 키 셋, LLM 키, 시드 비밀번호 둘이고, 비밀번호와 키와 허용 IP 목록과 백업 버킷 이름의 값은 비어 있다

#### Scenario: compose가 정하는 주소
- **WHEN** 배포용 compose의 앱 환경을 읽으면
- **THEN** `DATABASE_URL`은 DB 서비스 주소와 DB 계정 치환으로, `EMBEDDING_BASE_URL`은 임베딩 서버 서비스 주소로 정해진다

#### Scenario: 저장소에 배포 `.env`가 없다
- **WHEN** `.gitignore`를 읽으면
- **THEN** `deploy/.env`가 제외된다
