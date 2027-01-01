# Proposal

## Why

대출 기록의 원본은 이 시스템인데 백업은 배포할 때만 생기고, 그 파일도 DB와 같은 VM 디스크에 있다. 디스크가 망가지거나 VM을 잘못 지우면 DB와 백업이 함께 사라진다. 실제 대출 기록을 받기 전에 매일 백업하고 VM 밖에도 보관해야 한다(로드맵 65번).

## What Changes

- 매일 03:00(서울 시간)에 VM이 DB를 백업해 비공개 Google Cloud Storage(GCS) 버킷에 올린다. VM이 꺼져 있어 놓친 백업은 다시 켜졌을 때 한 번 한다.
- VM에는 매일 백업 최근 3개와 배포 백업 최근 5개만 남긴다. 업로드가 성공한 뒤에만 지운다. 손으로 만든 백업은 지우지 않는다.
- GCS의 백업은 만든 지 30일이 지나면 버킷의 수명 주기 규칙이 지운다.
- VM에는 버킷에 새 파일을 만드는 권한만 준다. VM에서는 올린 백업을 읽거나 덮어쓰거나 지울 수 없다. 이를 위해 VM 전용 서비스 계정(프로그램이 쓰는 GCP 계정)을 새로 만든다. 키 파일은 만들지 않는다.
- 배포 `.env`에 버킷 이름(`BACKUP_BUCKET`)을 더한다.
- 새 DB 서버에 복원하는 절차를 문서에 더한다. 지금 되돌리기 절차(`deploy/README.md` 10절)는 같은 DB 서버를 전제로 해서, VM을 잃은 경우에는 분석용 DB 역할이 없어 실패한다.
- GCS에서 받은 백업을 내 PC의 빈 DB 서버에 실제로 복원해 확인한다.

**하지 않는 것**: 백업 실패 알림(다음 change인 장애 감지에서 한다), 특정 시점 복구(WAL 보관), Cloud SQL, 배포 백업의 업로드, 백업 파일 자체 암호화, 자동 복원, 현황판 표시. 앱 코드·API·DB 스키마·화면은 바뀌지 않는다.

## Capabilities

### New Capabilities

- `platform/backup`: DB를 정해진 시각에 백업해 VM 밖에 보관하고, 오래된 백업을 지우고, 새 DB 서버에 복원하는 일.

### Modified Capabilities

- `platform/deployment`: "배포 환경 값"의 견본 키 집합에 백업 버킷 이름(`BACKUP_BUCKET`)을 더한다.

## Impact

- 새 파일: `deploy/backup.sh`, `deploy/systemd/`의 서비스·타이머 파일, `deploy/backup-lifecycle.json`, `tests/platform/test_backup.py`
- 고치는 파일: `deploy/.env.example`, `deploy/README.md`, `tests/platform/test_deployment.py`, `docs/roadmap.md`·`docs/roadmap-history.md`·`docs/decisions.md`·`docs/deferred.md`(archive 때)
- `deploy/deploy.sh`는 바뀌지 않는다. 배포 백업의 정리는 매일 백업이 맡는다
- 저장소 밖(사용자가 한다): GCS 버킷, VM 전용 서비스 계정, VM의 서비스 계정 교체(VM을 한 번 멈춰야 해서 몇 분 동안 서비스가 끊긴다), VM에 타이머 설치
- 비용: GCS 보관 요금이 더해진다. 실제 덤프 크기를 잰 뒤 예상 금액을 확인한다
- 개인정보: 회원 이름과 전화번호가 든 백업이 GCS에도 남는다. 회원을 지워도 백업에는 보관 기간 동안 남는다
