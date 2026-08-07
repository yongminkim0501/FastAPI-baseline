# fastapi-baseline

도메인 중심 FastAPI 프로젝트 생성기. 명령은 두 개입니다.

```bash
baseline new myapp          # 인프라만, 도메인 0개
baseline add-domain <name>  # 도메인 폴더 하나, 기존 파일은 건드리지 않음
```

## 설치

[uv](https://docs.astral.sh/uv/)가 필요합니다.

```bash
brew install uv          # macOS
# curl -LsSf https://astral.sh/uv/install.sh | sh   # Linux
```

```bash
uv tool install git+https://github.com/yongminkim0501/FastAPI-baseline
```

`uv tool install`은 `pip install`이 아니라 **`pipx install`에 대응**합니다. `baseline`은
import해서 쓰는 라이브러리가 아니라 터미널 명령어이고, 게다가 프로젝트를 *만들기 전에*
쓰는 도구라 특정 venv 안에 있으면 안 됩니다. `uv tool`은 격리된 전용 환경에 설치하고
명령어만 PATH에 노출하므로, 어디서든 실행되면서 다른 프로젝트와 의존성이 섞이지 않습니다.

pipx를 쓴다면 동일합니다.

```bash
pipx install git+https://github.com/yongminkim0501/FastAPI-baseline
```

설치 없이 한 번만 써보려면:

```bash
uvx --from git+https://github.com/yongminkim0501/FastAPI-baseline baseline new myapp
```

관리:

```bash
uv tool upgrade fastapi-baseline
uv tool uninstall fastapi-baseline
```

### 생성기를 직접 개발할 때

```bash
git clone https://github.com/yongminkim0501/FastAPI-baseline
uv tool install --editable ./FastAPI-baseline
```

`--editable`이면 템플릿을 고쳤을 때 재설치 없이 즉시 반영됩니다. 단, 저장소를 옮기거나
지우면 설치가 깨집니다.

## 사용

```bash
cd ~/projects
baseline new my-service
cd my-service
uv sync && cp .env.example .env
uv run pytest                     # 도메인 0개인데 초록

baseline add-domain post          # /api/v1/posts 자동 마운트
uv run pytest                     # post 테스트 5개 추가로 통과

uv run alembic revision --autogenerate -m "add post"
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

http://localhost:8000/docs

도메인을 잘못 만들었으면 `app/domains/post/`와 `tests/domains/test_post.py`만 지우면
됩니다. 기존 파일을 수정하지 않았으니 정리할 게 그 둘뿐입니다.

> 생성기 저장소 안에서 `baseline new`를 실행하지 마세요. 프로젝트가 중첩됩니다.

## 왜 명령이 다섯이 아니라 둘인가

생성기를 나누는 기준은 "무엇을 만드나"가 아니라 **"기존 파일을 수정해야 하나"**입니다.
`new`와 `add-domain`은 수정이 0이고, 그래서 멱등성·브랜치 간 충돌 없음·폴더 삭제만으로
롤백이 전부 공짜로 따라옵니다.

하위 생성기(`add-endpoint`, `add-repo`)는 전부 파일을 수정하므로 별개의 범주이고
나중 순서입니다. 그것들도 **한 도메인 폴더 안에서만** 수정합니다.

## 생성되는 구조

```
myapp/
├── app/
│   ├── main.py            앱 팩토리
│   ├── api/router.py      모든 도메인을 자동 탐색으로 마운트
│   ├── core/              설정, 로깅, 탐색, DomainError → HTTP 매핑
│   ├── database/          Base, 세션, 요청 스코프 의존성, 모델 레지스트리
│   ├── shared/            UUID·타임스탬프 믹스인, 페이지네이션 DTO
│   └── domains/           도메인당 폴더 하나
├── tests/
│   ├── conftest.py                 테스트 DB + HTTP 클라이언트 fixture
│   └── test_domain_boundaries.py   도메인 간 import 규칙 강제
└── alembic/
```

도메인 하나는 9개 파일입니다.

```
app/domains/<name>/
├── router.py        ★ `router` 객체 노출 — 이걸로 마운트됨
├── public.py        ★ 다른 도메인이 import할 수 있는 유일한 모듈
├── service.py         비즈니스 규칙
├── repository.py      데이터 접근, 규칙 없음
├── model.py           SQLAlchemy
├── schema.py          Create / Update / Read
├── dependencies.py    이 도메인의 composition root
├── exceptions.py      DomainError 서브클래스
└── __init__.py
```

여기에 `tests/domains/test_<name>.py`가 따라옵니다 — 생성 / 중복 충돌 / 404 /
페이지네이션 / 수정·삭제를 덮는 5개 테스트가 바로 통과합니다.

## 두 개의 계약

나머지는 전부 관례이고, 이 둘만 강제됩니다.

1. **`router.py`가 `router` 객체를 노출한다.** `app/core/discovery.py`가
   `app/domains/`를 훑어 각 `router` 모듈을 import하고 마운트합니다. 손으로 등록하는
   곳이 없어서 `add-domain`이 파일 생성만 하고 끝날 수 있습니다.
2. **`public.py`가 다른 도메인이 import할 수 있는 유일한 모듈이다.** 도메인의 service,
   repository, model은 그 도메인 전용입니다. `tests/test_domain_boundaries.py`가 모든
   도메인 파일을 파싱해서 위반 시 빌드를 깹니다.

2번이 도메인을 삭제 가능하게 유지하는 규칙입니다. `public` 너머로 손이 뻗지 않으면,
폴더를 지웠을 때 깨지는 건 그 도메인에 의존한다고 선언한 코드뿐이고, 비즈니스 규칙이
조용히 누락되는 대신 import 시점에 시끄럽게 깨집니다.

중요한 건 파일 목록이 아니라 계약이라서, **내부가 템플릿과 전혀 다르게 생긴 도메인도
두 계약만 지키면 들어맞습니다.** 나중에 통합(fastapi-users, langgraph, celery)이
끼워질 자리가 바로 여기입니다.

## 개발

```bash
uv sync
uv run pytest                        # 통합 관문까지 전부
uv run pytest -m "not integration"   # 빠른 루프, 네트워크 불필요
uv run ruff check .
```

`tests/test_generated.py`가 수용 테스트이자 실질적인 명세입니다. 프로젝트를 생성하고
도메인 2개를 추가한 뒤, **그 프로젝트 자신의** pytest·ruff·mypy·alembic autogenerate를
돌립니다. 그리고 설계 전체가 걸린 속성도 검증합니다 — `add-domain` 후 기존 파일이
바이트 단위로 동일한지.

## 포함하지 않은 것

도메인 특성 프레임워크는 의도적으로 범위 밖입니다. `fastapi-users`, langgraph 같은
것들은 자기만의 router·service·repository 모양을 들고 와서 도메인 슬롯을 통째로
점유하므로, 균일한 도메인 템플릿에서 나올 수가 없습니다. 이들은 세 번째 범주 —
통합 — 에 속하고 `baseline/templates/integrations/` 아래 자기 템플릿을 갖게 되며,
아직 구현되지 않았습니다.
