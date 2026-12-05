# Oracle Cloud 운영 배포

목표는 오사카 리전의 Ubuntu ARM64와 VM.Standard.A1.Flex다. OCI에서 인스턴스를 만들기 전에 해당 리전의 용량, 이미지 호환성과 CPU·메모리·디스크를 확인한다. 로컬 ARM64에서 수행한 검증은 OCI 용량이나 네트워크 검증을 대신하지 않는다.

- [Oracle 인스턴스 생성](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/launchinginstance.htm)
- [OCI 네트워크 보안 그룹](https://docs.oracle.com/en-us/iaas/Content/Network/Concepts/networksecuritygroups.htm)

## 구성 및 공개 조건

개발 Compose와 운영 Compose의 프로젝트 및 볼륨은 별개다. Caddy만 호스트에 HTTP/HTTPS를 게시하며 기본 바인딩은 127.0.0.1이다. Caddy는 같은 출처 /api/v1 요청을 api:8000으로 전달한다. DB는 내부 네트워크에서만 접근 가능하다. 로그는 컨테이너별 10 MB 파일 3개로 제한한다. DB와 Caddy 인증서 볼륨은 재배포 중 유지한다.

검증에서는 loopback 바인딩, 빈 `YES24_API_KEY`, `YES24_LIVE_ENABLED=false`를 유지한다. 실제 발급 키는 기본키이며, 공개 운영 전 DNS와 HTTPS 인증서 발급 가능 여부를 확인한다. OCI NSG와 Ubuntu 방화벽에서 SSH는 관리 CIDR로 제한하고, 공개를 승인한 후 80/443만 열어 준다. 3306 및 8000은 허용하지 않는다. Caddy로 직접 들어오는 트래픽을 전제로 한 구성이다. 로드밸런서를 추가할 때는 신뢰할 프록시 체인을 다시 검증한다.

## 배포와 재배포

저장소를 준비하고 승인된 FE SHA의 깨끗한 소스 경로를 FE_SOURCE_DIR에 지정한다. 환경 파일은 .env.production.example에서 생성하여 모드 0600으로 관리한다. 앱 사용자와 root 비밀번호는 서로 다르게 생성하며 API에는 앱 사용자 비밀번호만 전달된다. 비밀값을 터미널 출력, 명령 기록, Git에 남기지 않는다.

아래 명령은 새 로컬 검증 및 운영 재배포에서 같은 프로젝트와 환경 파일을 사용한다. 운영 업그레이드 전에 백업하고 쓰기를 중단한다. `&&` 체인은 마이그레이션 실패 시 API 기동을 중단한다.

```sh
dc() { docker compose --env-file .env.production -f docker-compose.prod.yml "$@"; }
dc config --quiet &&
dc build api fe &&
dc up -d --wait db &&
dc stop api &&
dc run --rm migrate &&
dc up -d --wait api fe caddy
dc exec -T api alembic current
dc exec -T api python -c 'import urllib.request as r; print(r.urlopen("http://127.0.0.1:8000/health/db").status)'
dc logs --tail 100 api db caddy
```

기준 Alembic head는 e31b6a492cf0이다. 최초 배포에서도 DB가 정상 상태에 도달한 뒤 명시적으로 마이그레이션한다. 운영에서 자동 downgrade를 실행하지 않는다. 애플리케이션 이미지로 롤백할 때는 이전 이미지의 DB 호환성을 확인하고, 스키마 복구가 필요하면 별도 검증한 백업을 새 DB에 복원한 뒤 전환한다.

## YES24 요청 예산과 배포 시 보존 데이터

기본키 공식 한도는 일 20,000회 및 초당 10회다. 초기 운영에는 `YES24_DAILY_BUDGET=18000`, `YES24_SECOND_BUDGET=8`, `YES24_MINUTE_BUDGET=480`, `YES24_CONCURRENCY=4`를 사용한다. [YES24 공식 호출 한도](https://developers.yes24.com/docs#rate-limit)

상품 메타데이터 캐시는 `YES24_METADATA_CACHE_TTL_SECONDS=0`으로 기본 비활성화돼 있다. 운영에서 최신성 범위를 검토한 후 초 단위 TTL과 `YES24_METADATA_CACHE_MAX_ENTRIES`(기본 1,024개)를 환경 파일로 설정한다. 설정을 바꾼 뒤 API 컨테이너를 재생성한다. 재시작 후 첫 요청은 메타데이터 캐시가 비어 있으므로 기존 호출 예산 안에서 필요한 항목을 다시 조회한다. [YES24 임시 캐시 정책](yes24-api.md#상품-메타데이터-임시-캐시)

컨테이너를 재생성하거나 이미지를 롤백할 때도 동일한 Compose 프로젝트와 `limiter_state` 영구 볼륨을 보존한다. 운영 YES24 API Key는 이 서버 전용이며, 다른 서버·프로젝트 또는 개발 도구에 공유하지 않는다. 이 볼륨의 `yes24-budget.json`은 MySQL 백업과 별도로 보존한다. 상태 복구가 필요하면 실제 호출을 비활성화하고 YES24 이용 현황과 상태 파일을 먼저 대조한다. 카운터 영속화 이전의 당일 호출은 자동 인계되지 않으므로, 첫 활성화는 KST 자정 이후에 진행하거나 YES24에 표시된 당일 잔여량에 맞춰 예산을 낮춘다. [운영 보안 정책](production-security.md)

## 백업 및 복원 리허설

```sh
scripts/backup-production.sh .env.production /absolute/private/backup-dir
scripts/verify-mysql-restore.sh /absolute/private/backup-dir/readpalette-YYYYMMDDTHHMMSSZ.sql
```

백업은 일반 앱 자격 증명으로 실행하며 비밀번호를 명령행 인수에 넣지 않는다. 출력 경로는 Git 작업 트리 밖에 둔다. 스크립트는 실패한 덤프를 최종 파일로 남기지 않는다. 보존 기준은 매일 7개와 매주 4개이며, 운영자가 암호화된 별도 저장소로 복제하고 만료된 사본을 정리한다. 복원 리허설은 네트워크를 차단한 임시 MySQL의 tmpfs에서 수행하며 검증 컨테이너만 정리한다.
