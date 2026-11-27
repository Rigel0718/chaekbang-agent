# Spec Delta

## MODIFIED Requirements

### Requirement: 임베딩 서버와 같은 모델·입력 한도
임베딩 모델 이름과 입력 한도는 앱 설정과 `docker-compose.yml`의 임베딩 서버, 배포용 compose(`deploy/docker-compose.yml`)의 임베딩 서버가 MUST 같은 값을 쓰고, 두 compose는 값을 환경변수 치환이 아닌 리터럴로 적는다. 띄울 모델 저장소(`TEI_MODEL_ID`)도 두 compose가 같다. 벡터 차원은 벡터 열을 정의하는 스키마 상수 하나만 쓴다.

#### Scenario: compose와 설정이 같다
- **WHEN** `docker-compose.yml`의 임베딩 서버 환경을 읽으면
- **THEN** 모델 이름과 입력 한도가 치환 없는 값이고 설정의 기본값과 같다

#### Scenario: 배포용 compose와 설정이 같다
- **WHEN** 배포용 compose의 임베딩 서버 환경을 읽으면
- **THEN** 모델 이름과 입력 한도가 치환 없는 값이고 설정의 기본값과 같으며, 띄울 모델 저장소가 `docker-compose.yml`과 같다

#### Scenario: 인코더 차원
- **WHEN** 임베딩 인코더를 만들면
- **THEN** 차원은 벡터 열의 스키마 상수와 같다
