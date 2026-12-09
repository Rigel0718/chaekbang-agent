# 벤치 장서

"공식 서지는 한 번만 두고 기관은 장서만 갖는다"는 설계를 실제 규모에서 확인하려고, 도서관 정보나루의 공개 도서관 장서 목록을 받아 **벤치용 DB(`chaekbang_bench`)**에 서비스와 같은 스키마(`libraries`, `books`, `library_books`, `holdings`)로 싣는다. 서비스 경로가 아니고 개발 환경에서만 돌린다. 스펙은 `platform/bench-collection`이다.

```bash
uv run python -m evals.bench.libraries --dry-run    # 도서관 목록 받기 미리 보기 (실제 받기는 한 번만, 파일이 있으면 멈춤)
uv run python -m evals.bench.plan --stage s         # 장서 수 묶음과 씨앗 값으로 받을 도서관 고르기 (외부 호출 없음, --seed, --page-size)
uv run python -m evals.bench.fetch --dry-run        # 장서 받기 미리 보기: 남은 도서관과 남은 예상 호출 수
uv run python -m evals.bench.fetch --max-calls N    # 장서 받기 (N은 승인받은 호출 수, 이어 받기, --stage, --page-size, --skip 코드)
uv run python -m evals.bench.load --init            # 벤치용 DB 만들기·마이그레이션 뒤 싣기 (다음부터는 --init 없이)
uv run python -m evals.bench.report                 # 겹침과 적재 숫자 (읽기만)
```

종료 코드는 0 완료, 1 전제 조건(키 없음, 앞 단계 파일 없음, 벤치용 DB가 아님), 2 호출 상한이나 외부 장애로 덜 받고 멈춤이다.

벡터와 검색 측정(`add-bench-vector-search`)은 아래 "벡터와 검색 측정" 절에 있다.

## 외부 호출

- 정보나루만 부른다(`LIBRARY_BIGDATA_KEY`). LLM 호출은 없다.
- **하루 한도는 등록하지 않은 IP면 500번이다**(2026-12-08 확인: "1일 500건 이상 요청 시 IP 등록이 필요합니다"). 같은 키의 다른 호출(서지 채움 등)과 함께 센다. 닿으면 `rate_limited`로 멈추고 다음 날 이어 받는다.
- 부르는 실행은 `libraries`와 `fetch` 둘뿐이다. **실행 전에 미리 보기로 호출 수를 세어 승인받고**, `fetch`에는 승인받은 수를 `--max-calls`에 그대로 넣는다. 닿으면 받은 쪽을 남기고 멈춘다(종료 코드 2).
- 엔드포인트(`/libSrch`, `/itemSrch`)와 응답 키는 `app/central/external/data4library/definitions.py`에만 있다. 키를 붙이는 곳도 그 패키지의 `client.py` 하나다. 서비스 코드는 이 두 호출을 쓰지 않는다.
- 한 번에 500건을 받는다. 1,000건은 2026-12-08에 빈 응답이었다. 다시 되는지 보고 올리려면 `plan`과 `fetch`에 같은 `--page-size`를 넣는다. 쪽 크기가 바뀐 도서관은 처음부터 다시 받는다.

## 파일 (`data/`, 저장소에 넣지 않는다)

| 파일 | 내용 |
| --- | --- |
| `libraries.json` | 받은 날짜, 전체 도서관 수, 도서관마다 코드·이름·장서 수(비었거나 숫자가 아니면 `null`이고 고르기에서 빠진다) |
| `plan_<단계>.json` | 단계, 씨앗 값, 쪽 크기, 예상 호출 수, 고른 도서관과 묶음 |
| `items/<도서관 코드>.jsonl` | 한 줄이 책 한 종. 서지 값 몇 개와 청구기호 목록(사본)만 남긴다 |
| `items/<도서관 코드>.state.json` | 전체 건수, 받은 쪽 수와 줄 수, 다 받음 여부 |

- 표지 주소(`bookImageURL`)는 이용 제한이 있어 응답을 읽을 때 버린다. 파일과 DB 어디에도 없다. 인증키도 파일·출력·오류 문구에 남지 않는다.
- 한 줄은 책 한 종이고 그 안의 청구기호 목록이 사본이다. 응답에 등록번호는 없다. 등록일이 최신인 것부터 온다.
- 쪽 하나를 `jsonl`에 붙인 뒤에 상태를 고친다. 그 사이에 멈추면 다음 실행이 상태가 아는 줄 수로 파일을 맞춘 뒤 이어 받는다.
- 받기는 고른 순서대로 가다가 외부 장애나 한도에서 멈춘다. 한 도서관이 계속 실패해 뒤를 막으면 `--skip <도서관 코드>`로 건너뛴다. 건너뛴 도서관은 다 받음이 아니라서 실리지 않는다.
- 이어 받는 도중 전체 건수가 달라지면 쪽 경계가 밀렸을 수 있어 그 도서관만 처음부터 다시 받는다.
- 예상 호출 수는 장서 수(권)로 센 위쪽 어림이다. 첫 쪽을 받은 도서관은 미리 보기가 실제 전체 건수(종)로 다시 센다.

## 고르기

- 단계마다 장서 수 묶음(범위와 도서관 수)을 `plan.py`의 `STAGES`에 코드값으로 둔다. 작은 단계 `s`는 1,000~5,000권 6곳, 5,000~15,000권 3곳, 15,000~30,000권 1곳이다. 범위는 아래 이상, 위 미만이다.
- 가운데 단계 `m`은 `s`에 5,000~15,000권 10곳, 15,000~30,000권 10곳, 30,000~60,000권 5곳을 더한 35곳이다. 묶음 이름이 같으면 섞은 순서가 같아 `s`에서 고른 도서관이 그대로 들어 있고, 이미 받은 곳은 다시 받지 않는다.
- 묶음 안에서는 도서관 코드로 줄 세운 뒤 씨앗 값으로 섞어 앞에서부터 고른다. 같은 목록 파일, 단계, 씨앗 값이면 결과가 같다.
- 묶음에 도서관이 모자라면 있는 만큼 고르고 모자란 수를 출력한다.
- 더 큰 단계(`l`)의 묶음은 `m`의 결과를 본 뒤 정한다.

## 벤치용 DB

- 이름은 코드값 `chaekbang_bench`다. 주소는 `DATABASE_URL`의 데이터베이스 이름만 바꿔 만든다(새 `.env` 값 없음).
- `load`와 `report`는 접속한 뒤 DB에 이름을 물어(`current_database()`) 벤치용 이름이 아니면 한 줄도 쓰지 않고 멈춘다. 개발 DB(`chaekbang`), 테스트 DB, VM에는 싣지 않는다.
- `load --init`이 데이터베이스를 만들고 지금 마이그레이션을 끝까지 올린다. 새 마이그레이션은 없다.
- 지우려면 `DROP DATABASE chaekbang_bench`다(서비스 자료가 아니다).

## 싣는 규칙

- 다 받은 도서관마다 기관 하나(`<도서관 이름> [벤치 <코드>]`)를 만든다. 기관마다 트랜잭션 하나이고, 이미 있는 이름은 건너뛰어 다시 돌려도 같다. 덜 받은 도서관은 싣지 않는다.
- 공식 서지는 ISBN마다 하나다. 여러 도서관에 같은 ISBN이 있으면 먼저 실은(코드 순서) 값을 둔다. 출처는 `data4library`다. 발행일(연도만 온다), 소개, 표지, 정가는 비어 있다.
- 기관 도서는 기관마다 ISBN마다 하나이고 공식 서지에 연결된다(채움 상태 `enriched`). 서명과 저자는 그 도서관의 값이다.
- 사본은 청구기호 하나마다 한 권이고, 청구기호가 없으면 한 권이다. 등록번호는 `B<도서관 코드>-<일련번호>`, 청구기호는 별치기호·주제분류·도서기호·복본기호를 이은 값, 입수 구분은 `unknown`, 출처는 `imported`다.
- ISBN이 978·979로 시작하는 올바른 ISBN-13이 아니거나 서명이 빈 책은 싣지 않고 수를 센다. 부가기호가 5자리 숫자가 아니면 부가기호만 비우고 책은 싣는다.
- 서명 정리(`split_title`), ISBN 확인, 저자 키(`author_keys`), 분류기호(`kdc_key`)는 서비스의 함수를 그대로 부른다. 저자가 없는 책은 저자를 빈 문자열로 싣는다(서비스의 채움은 이런 책을 만들지 않는다).

## 벡터와 검색 측정

벤치 장서에 공식 서지 벡터를 싣고, 주제로 찾기의 검색 시간과 HNSW 색인을 측정한다(`add-bench-vector-search`). 측정만 하고 제품 코드·마이그레이션은 바꾸지 않는다. 벤치용 DB에만 쓴다.

```bash
uv run python -m evals.bench.embed export                 # 공식 서지의 글을 파일로 (읽기만, --library-code 코드로 좁힘)
# (사용자) Colab에서 colab_embed.ipynb로 벡터 파일 둘을 만들어 data/에 둔다
uv run python -m evals.bench.embed import                 # 벡터 싣기 (다시 돌려도 같다)
docker compose --profile embedding up -d embedder         # 일치 확인 때만 켠다
uv run python -m evals.bench.embed import --verify 100    # 표본 100건을 로컬 서버로 다시 만들어 비교 (기준 0.999, --threshold)
docker compose stop embedder
uv run python -m evals.bench.search                       # 주제로 찾기 시간 (읽기만, --library-code, --repeat 5, --warmup 1)
uv run python -m evals.bench.index                        # HNSW 색인 만들기와 비교 (--library-code, --k 30, --maintenance-work-mem 1GB)
uv run python -m evals.bench.index --drop                 # 이 실행이 만든 색인만 지운다
```

종료 코드는 0 완료, 1 전제 조건(벤치용 DB가 아님, 파일 없음, 건수·차원·모델 불일치, 일치 확인 실패, 측정할 질의·기관 없음), 2 임베딩 서버 장애(일치 확인 때만)다.

### 글

- 제품의 텍스트 규칙(버전 2, 종류 `full`) 그대로다. 벤치 장서는 정보나루 장서 목록에 소개가 없어 **서명과 분류(KDC 대분류 이름)뿐**이다. 가운데 19자, 가장 긴 글 298자다.
- 그래서 추천 품질은 보지 않는다. 시간·저장 크기는 벡터 수와 차원으로 정해져 글과 무관하고, 재현율은 "이 자료에서의 값"이다.

### Colab 순서 (사용자, 2026-12-09에 겪은 대로)

1. colab.research.google.com > 파일 > 노트북 업로드 > `evals/bench/colab_embed.ipynb`(`\\wsl.localhost\Ubuntu-22.04\home\…\chaekbang-agent\evals\bench\colab_embed.ipynb`).
2. 런타임 > 런타임 유형 변경 > T4 GPU.
3. 셀 1: `onnxruntime-gpu`·`tokenizers` 설치, 실행기 목록에 `CUDAExecutionProvider`가 있는지 본다. 없으면 멈춘다.
4. 셀 2: 파일 선택으로 `data/embed_texts.jsonl`을 올린다. 머리(모델·종류·건수)를 확인한다.
5. 셀 3: 모델(2.28GB)을 `/content/model`에 실제 파일로 받고, `tokenizer.json`으로 512토큰에서 자르고, ONNX를 GPU로 돌려 CLS 풀링·길이 1로 맞춘다. 260,666건에 1,096초 걸렸다.
6. 셀 4: `embed_vectors.npy`(절반 정밀도, 약 530MB)와 `embed_ids.npy`를 내려받아 `data/`에 둔다.
7. 끝나면 런타임 > 런타임 연결 해제 및 삭제, Drive에 올린 파일도 지운다.
8. 내 PC에서는 `data/` 안의 `embed_texts.jsonl`·`embed_vectors.npy`·`embed_ids.npy`만 지운다. **`data/` 폴더째 지우지 않는다**: 정보나루 원본(`items/`, `libraries.json`, `plan_*.json`)과 결과 파일이 함께 사라지고, 원본은 다시 받는 데 며칠이 걸린다(2026-12-09에 한 번 사라졌다).

- 겪은 문제: `sentence-transformers`의 ONNX 실행은 함께 깔리는 `optimum`이 Colab의 `huggingface_hub`와 맞지 않아 멈췄다. Hugging Face 캐시의 링크로 받으면 onnxruntime이 가중치(`model.onnx_data`)를 모델 폴더 밖으로 보고 거부한다. 노트북은 둘 다 피하게 고쳐져 있다.

### 파일 (`data/`, 저장소에 넣지 않는다)

| 파일 | 내용 |
| --- | --- |
| `embed_texts.jsonl` | 첫 줄은 머리(모델 이름, 텍스트 버전, 종류, 건수, 도서관 코드), 다음 줄부터 책 id·글의 해시·글 |
| `embed_vectors.npy`, `embed_ids.npy` | Colab이 만든 벡터(float16, 건수 × 1024)와 책 id(int64). 순서가 글 파일과 같아야 싣는다 |
| `search_<날짜>.json` | 기관마다 추천 가능 수, 벡터 있는 수, 질의 수, 되풀이 수, 질의별 결과 권수, 전체·키워드·벡터의 p50·p95, PostgreSQL 설정, PC |
| `index_<날짜>.json` | 색인 이름, 이번에 만들었는지와 만든 시간, 크기, 벡터 수, k, 기관마다 색인 없는 시간과 조합(ef_search × 되풀이 훑기)별 시간·재현율·채운 권수·색인을 탔는지 |

### 규칙

- 가져오기는 건수·차원·모델 이름·텍스트 버전·종류가 틀리면 한 줄도 싣지 않는다. 책마다 내보낼 때의 해시가 지금 글의 해시와 같을 때만 싣고, 같은 해시로 이미 실린 책은 건너뛴다. `.npy`는 numpy 없이 읽는다.
- 검색 측정은 제품의 `find_by_topic`(기본 설정)을 그대로 부르고 키워드 순위·벡터 순위도 따로 측정한다. 질의는 추천 실험의 `topic.json` 30개, 질의 벡터는 저장해 둔 `query_vectors.json`만 쓴다(임베딩 서버 없음). 기관을 주지 않으면 추천 가능한 책 수로 가장 작은 곳·가운데·가장 큰 곳을 고른다.
- 색인 비교는 색인이 탈 수 있는 벤치 전용 쿼리(거리로 줄 세워 k개, 그 기관 책만)를 쓴다. 기준은 같은 쿼리를 색인 없이(`enable_indexscan` off) 돌린 결과다. 색인 쪽은 `enable_sort`·`enable_seqscan`을 끄고, `plan_cache_mode`를 `force_custom_plan`으로 둔다(저장된 계획이 설정을 무시하고 다시 쓰이는 것을 막는다). 색인은 병렬 없이 만든다(Docker `/dev/shm` 64MB).
- 색인(`bench_official_embeddings_hnsw`)은 약 2GB다. 다시 측정할 일이 없으면 `--drop`으로 지운다.

### 결과 (2026-12-09, 내 PC: CPU 8개·WSL2·메모리 7.8GB, PostgreSQL 기본 설정 `shared_buffers` 128MB)

자세한 값과 해석은 `openspec/changes/archive/2026-12-10-add-bench-vector-search/design.md`의 "결과" 절에 있다.

- 벡터: 260,666건, Colab T4 1,096초, 싣기 308초, 벡터 테이블 1,449MB. 로컬 서버와의 일치는 표본 100건 코사인 최소 0.999999975.
- 주제로 찾기 시간(ms, 질의 30개 × 5번):

| 기관 | 추천 가능 | 전체 p50 / p95 | 키워드 p50 / p95 | 벡터 p50 / p95 |
| --- | ---: | ---: | ---: | ---: |
| 732228 | 999 | 100 / 170 | 69 / 113 | 30 / 51 |
| 127015 | 8,877 | 584 / 826 | 486 / 690 | 140 / 248 |
| 111119 | 49,940 | 2,064 / 2,667 | 1,267 / 2,089 | 599 / 992 |

- HNSW 색인: 만들기 581초(병렬 없이), 1,984.5MB. k=30에서 999권·8,877권 기관은 색인 없는 쪽이 빠르고 정확했다(10ms·104ms, 재현율 1.0). 49,940권 기관만 색인이 빨랐다(458ms → 약 250ms, 재현율 0.92~0.93, ef 100~200 + 되풀이 훑기 `relaxed_order`).

### 맞춘 값 생성 열 전후 (2026-12-10, `add-compact-search-columns`, 같은 PC·같은 설정)

키워드 검색 칸의 비교용 값(`compact`)을 검색할 때 계산하지 않고 DB의 생성 열(`<칸>_compact`)에 저장해 둔 뒤 같은 기관 셋에서 다시 쟀다. 전후 파일은 `data/search_before_compact.json`, `data/search_after_compact.json`이다. 단위 ms, 질의 30개 × 5번.

| 기관 | 추천 가능 | 전체 p50 전 → 후 | 키워드 p50 전 → 후 | 키워드 p95 전 → 후 | 벡터 p50 전 → 후 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 732228 | 999 | 87 → 32 | 64 → 9 | 122 → 13 | 24 → 23 |
| 127015 | 8,877 | 580 → 171 | 446 → 44 | 636 → 60 | 129 → 126 |
| 111119 | 49,940 | 2,096 → 747 | 1,493 → 174 | 2,106 → 244 | 686 → 572 |

- 벤치용 DB에 마이그레이션을 올리는 데 1분 29초 걸렸다(공식 서지 260,666건, 기관 도서 547,685건을 다시 씀). 테이블 크기는 `books` 224 → 248MB, `library_books` 426 → 471MB다. 벤치 장서는 소개가 비어 있어서, 소개가 있는 실제 장서는 더 늘어난다.
- 49,940권 기관에서 낱말 2개(`공룡`, `그림책`)의 키워드 순위 계획에는 `ko_compact`·`normalize`가 없고 저장된 열만 비교한다(실행 168ms).
- 이제 큰 기관에서는 벡터 순위(p50 572ms)가 더 느린 단계다. 벡터 색인은 `add-bench-vector-search`의 결론대로 넣지 않았다.
- 마이그레이션 뒤 `library_books`의 VACUUM은 병렬로 돌면 Docker `/dev/shm`(64MB)이 모자라 실패했다. `VACUUM (PARALLEL 0, ANALYZE) library_books`로 돌린다.

## 하지 않는 것

- 제품의 적재 실행(`scripts/embed_books.py`)으로 벡터 만들기, 색인을 제품 마이그레이션에 넣기, 벤치 장서로 추천 품질 보기(소개가 없다).
- 서비스의 파일 가져오기(`holding-imports`)와 세 출처 채움으로 싣기. 정보나루 목록의 값만 쓴다.
- 기여자(`book_contributors`), 어린이 분류, 직원 계정, 회원, 대출 만들기.
- 서비스 화면·API·`.env` 변경.
