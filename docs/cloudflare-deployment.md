# Cloudflare Quick Tunnel 임시 배포

Cloudflare가 `https://<이름>.trycloudflare.com`에서 TLS를 종료한다. Cloudflared 2026.12.0은 전용 egress 네트워크에서 Cloudflare로 연결하고, 전용 내부 네트워크의 `172.30.55.2`에서 Caddy `172.30.55.3:80`으로 HTTP 요청을 보낸다. Docker 호스트에 게시되는 포트가 없으므로 공유기 포트포워딩도 필요 없다. 브라우저의 `/api/v1/*`와 `/health`는 같은 출처에서 FastAPI로, 페이지와 정적 파일은 Next.js로 전달된다.

## 신뢰 경계

Caddy는 Cloudflared의 고정 주소 하나만 허용하고 `CF-Connecting-IP`에서 사용자 IP를 읽는다. 연결 출처가 다르거나 Cloudflare가 전달한 프로토콜이 HTTPS가 아니거나 유효한 클라이언트 IP를 찾지 못하면 403을 반환한다. 현재 터널의 정확한 `Host`와 다르면 421을 반환한다. Caddy는 백엔드로 보낼 `X-Forwarded-For`를 확인한 IP 하나로, `X-Forwarded-Proto`를 `https`로 덮어쓴다. FastAPI의 Uvicorn은 기존 `web` 네트워크의 Caddy `172.30.54.10`만 신뢰하며, TrustedHostMiddleware에서도 현재 터널 호스트를 허용한다. JWT와 사용자·IP별 Rate Limit은 기존 규칙을 적용한다. 공개 경로의 `/docs`, `/redoc`, `/openapi.json`, `/health/db`는 404를 반환한다.

Docker 데몬에 접근하는 관리자와 두 프록시 컨테이너는 신뢰 경계 안에 있다. `tunnel_origin`과 `tunnel_egress`에 다른 컨테이너를 붙이지 않는다. Docker 네트워크에 `172.30.55.0/29` 충돌이 있으면 연결을 중단하고 Compose의 서브넷과 양쪽 고정 IP, Cloudflared의 `--url`, Caddy의 `bind`와 IP 매처를 함께 수정한 뒤 재검증한다.

- [Cloudflare 요청 헤더](https://developers.cloudflare.com/fundamentals/reference/http-headers/)
- [Cloudflare Origin 파라미터](https://developers.cloudflare.com/tunnel/reference/origin-parameters/)
- [Caddy 전역 옵션](https://caddyserver.com/docs/caddyfile/options)
- [Caddy reverse_proxy 헤더 처리](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

## 운영 스택 시작

Docker Desktop을 시작하고 BE 저장소에서 실행한다. 아래 절차는 기존 `readpalette-prod` 프로젝트, 빌드한 API·FE 이미지, Alembic head `e31b6a492cf0`를 전제로 한다. 전환 시 Caddy와 API가 잠시 재시작된다. 기존 `.env.production`은 보존하고, 프로젝트 이름과 DB 볼륨 이름을 확인한다. 운영 백업 절차는 [OCI 배포 문서](deployment.md)를 따른다.

```sh
cd ~/ReadPalette-BE
test -e .env.tunnel || (umask 077; cp .env.tunnel.example .env.tunnel)

dc_oci() {
  docker compose -p readpalette-prod --env-file .env.production -f docker-compose.prod.yml "$@"
}
dc_tunnel() {
  docker compose -p readpalette-prod --env-file .env.production --env-file .env.tunnel \
    -f docker-compose.prod.yml -f docker-compose.tunnel.yml "$@"
}

dc_oci ps
dc_oci exec -T api alembic current
dc_tunnel --profile quick-tunnel config --quiet
dc_tunnel --profile quick-tunnel stop cloudflared
TUNNEL_HOST=inactive.invalid dc_tunnel up -d --wait --no-build api fe caddy
dc_tunnel --profile quick-tunnel pull cloudflared
```

같은 프로젝트의 `mysql_data`와 `limiter_state`를 계속 사용한다. 마이그레이션 실행은 이번 전환에 필요 없다. 터널에서는 YES24 실제 호출과 캐시가 기본적으로 꺼져 있다. 일 18,000회, 초 8회, 분 480회, 동시 4개 설정과 상태 파일 및 단일 워커는 유지한다.

## YES24 실제 호출 활성화 및 비활성화

사용자가 실제 호출을 승인한 뒤 로컬 `.env.production`에 `YES24_API_KEY`를 설정하고, `.env.tunnel`의 `TUNNEL_YES24_LIVE_ENABLED`를 `true`로 바꾼다. `.env.production`의 `YES24_LIVE_ENABLED`는 OCI 구성에 적용되며 터널의 활성화 여부는 `TUNNEL_YES24_LIVE_ENABLED`로 결정된다. 메타데이터 캐시는 기본값 `0`으로 두고, 필요한 경우에만 `.env.tunnel`의 `TUNNEL_YES24_METADATA_CACHE_TTL_SECONDS`를 허용한 초 단위 TTL로 설정한다. 두 터널 변수를 셸에 `export`한 적이 있다면 먼저 `unset TUNNEL_YES24_LIVE_ENABLED TUNNEL_YES24_METADATA_CACHE_TTL_SECONDS`를 실행해 `.env.tunnel`의 값이 적용되도록 한다.

아래 명령으로 API만 재생성하고 실제 YES24 요청 없이 LIVE 및 캐시 설정을 확인한다. LIVE를 켰을 때 키가 비어 있으면 API가 시작에 실패한다. 구성 검증에는 비밀값을 출력하지 않는 `config --quiet`를 사용한다.

```sh
dc_tunnel config --quiet &&
  dc_tunnel up -d --no-deps --wait --no-build api &&
  dc_tunnel exec -T api python -c 'from app.core.config import get_settings; cfg = get_settings(); print(f"YES24 LIVE={cfg.YES24_LIVE_ENABLED}, cache TTL={cfg.YES24_METADATA_CACHE_TTL_SECONDS}s")'
```

실제 호출을 다시 끄려면 `.env.tunnel`의 `TUNNEL_YES24_LIVE_ENABLED=false`와 `TUNNEL_YES24_METADATA_CACHE_TTL_SECONDS=0`을 설정한 뒤 같은 명령을 실행한다. 결과가 `YES24 LIVE=False, cache TTL=0s`인지 확인한다. API 재생성 후에도 `limiter_state`의 누적 상태를 계속 사용한다. 호출 예산을 지키려면 같은 YES24 키로 다른 실행 환경에서 동시에 실제 호출을 보내지 않는다.

## Quick Tunnel 개통 및 Host 적용

외부 공개가 승인된 뒤 실행한다. 이메일 제한이 필요하면 시작 전에 `.env.tunnel`의 `TUNNEL_ALLOWED_MAIL`에 허용할 주소를 쉼표로 구분해 입력한다. Cloudflared는 `--allowed-mail`로 전달된 주소에 일회용 PIN을 보낸다. 이메일 값을 비워 두면 URL을 아는 사람이 접속할 수 있다. 허용 목록을 바꾸면 새 터널과 새 URL이 발급된다. 2026.12.0 이미지에는 `--url`, `--no-autoupdate`, `--allowed-mail` 옵션이 있다. [Quick Tunnel과 이메일 인증](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

```sh
dc_tunnel --profile quick-tunnel up -d --no-deps --force-recreate cloudflared
dc_tunnel --profile quick-tunnel logs --tail 50 cloudflared
```

로그에 나온 `https://<이름>.trycloudflare.com`에서 호스트만 복사한다. 아래 입력값을 실제 호스트로 교체한다. URL이 발급되어도 정확한 호스트가 적용되기 전에는 요청이 Caddy를 통과하지 않는다.

```sh
quick_host='발급된-호스트.trycloudflare.com'
printf '%s\n' "$quick_host" | grep -Eq '^[a-z0-9]+(-[a-z0-9]+)*\.trycloudflare\.com$' &&
  sed -i '' "s/^TUNNEL_HOST=.*/TUNNEL_HOST=$quick_host/" .env.tunnel &&
  TUNNEL_HOST="$quick_host" dc_tunnel up -d --wait --no-build api caddy
```

## 외부 접속 검증

Mac과 다른 네트워크의 브라우저에서 발급 주소를 연다. 이메일 인증을 켰다면 미허용 이메일의 접근이 차단되고, 허용 이메일은 PIN 입력 후 접속되는지 확인한다. 개발자 도구에서 `/`·정적 파일·`/health`의 200, 페이지의 같은 출처 `/api/v1/*` 요청, 미인증 `/api/v1/users/me`의 401을 확인한다. `/docs`, `/redoc`, `/openapi.json`, `/health/db`는 404여야 한다. 외부 HTTP에서 서비스 응답을 받을 수 없어야 한다. 이 검증에는 YES24 상품 조회가 필요 없다.

이메일 인증을 끈 경우 외부 네트워크에서 다음 상태를 확인할 수 있다.

```sh
for endpoint in / /health /api/v1/users/me /docs /redoc /openapi.json /health/db; do
  curl -sS -o /dev/null -w "%{http_code} $endpoint\n" "https://$quick_host$endpoint"
done
```

## 종료, 주소 변경 및 OCI 구성 복귀

```sh
dc_tunnel --profile quick-tunnel stop cloudflared
```

종료 후 DB와 limiter 상태는 기존 볼륨에 남는다. 재시작할 때는 개통 절차를 다시 실행하고 새 호스트를 `.env.tunnel`에 반영한 뒤 공유 주소를 갱신한다. Quick Tunnel은 테스트용이며 주소와 가용성이 보장되지 않는다. 제출 기간에는 Mac을 전원에 연결하고 시스템 절전을 방지한다. 예를 들어 터미널에서 `caffeinate -i`를 실행해 두고 제출이 끝나면 Ctrl-C로 종료한다. 재부팅 후 Docker Desktop과 운영 스택을 확인한다. Cloudflared는 자동 재시작하지 않으므로 공개가 필요한 경우 개통 단계부터 다시 진행한다. [Quick Tunnel 운영 한계](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

기존 OCI Compose 설정으로 돌아갈 때는 터널을 먼저 멈춘 다음 다음 명령을 실행한다. 같은 Mac에서 복귀하면 `.env.production`에 지정한 기존 바인딩과 포트가 복구된다. 별도 OCI 서버로 이전하는 경우 이 Mac의 Docker 볼륨은 자동 이전되지 않으므로 기존 문서의 DB 백업·복원 및 limiter 상태 보존 절차를 따른다.

```sh
dc_tunnel --profile quick-tunnel stop cloudflared
dc_oci config --quiet && dc_oci up -d --wait --no-build api fe caddy
dc_oci ps
```
