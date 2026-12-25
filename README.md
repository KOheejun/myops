# MyOps (2026-12-25)

AI 업무를 예약·이벤트·수동으로 실행하고, 사람 승인 뒤에만 바깥에 영향을 주는 로컬 운영 플랫폼.
Python 표준 라이브러리 + SQLite. AI 코딩 도구(Claude)로 작성.

## 실행
    VERIFY.cmd        (처음 한 번: 이 PC에서 되는지 확인 → docs/pc-check.txt)
    START.cmd         (http://127.0.0.1:8780, 하루 한 번 실행, 공고 실시간 확인)
    python -m myops.app serve --demo                  (가상 자료 시연)
    python -m myops.app eval                          (품질 평가·회귀)
    python -m myops.app run [--live]
    python -m myops.app journal <제목> --srt a.srt b.srt
    python -m myops.app push <요약.md> --lecturelens <LectureLens 폴더>
    python -m myops.app serve --transcribe <rode-subtitles 폴더>   (기존 감시기를 끄고)
    python -m myops.app receipt <ID> <접수메일파일>
    python -m myops.app retry <ID>

PC별 경로는 `data/local.json`(git 제외): `audio_root`, `whisper_python`, `rode_tool`, `ollama_model`.

## 워크플로
| 이름 | 흐름 | 검증 |
|---|---|---|
| 채용(career_scout) | 수집→유효성→적합도→근거 초안→(로컬 모델 질문)→승인→패키지 | 테스트, 가상 화면 |
| 녹음 전사 | 확인→faster-whisper→SRT 검사 | 테스트, RTX 2060 SUPER 실측(docs/measurements.md) |
| 하루 기록(journal) | SRT→시간순 초안→승인→확정 | 가상 SRT |
| Notion 업로드 | 승인→LectureLens `notion_push.py` 1회 | 테스트는 가짜 업로더, 실제 시험은 docs/measurements.md |

## 구조
- 워크플로는 `Step(name, run, tools, approval)` 목록. 상태·시도·로그는 SQLite.
- 도구는 step 선언과 POLICY가 모두 허용할 때만 전달(샌드박스는 아님).
- 승인은 화면에 보인 내용의 해시에 묶임. 바뀌면 재승인.
- 지원 문서는 등록된 사실 문장만 조립하고, 그 밖의 문장은 차단.
- 모델: 로컬(Ollama, `MYOPS_OLLAMA_MODEL`) 우선. 외부 API는 공개 정보 + 예산이 있을 때만이며 현재 연결 안 함(비용 0원).
  RTX 2060 Super 8GB에서는 전사와 LLM을 동시에 올리지 말 것(자동 조정 없음).

## 품질 평가
`eval/cases.json`: 마감 문구, 지어낸 경험, 적합도 점수, 미승인 실행. 하나라도 틀리면 실패한다(GitHub Actions가 push마다 테스트와 평가를 실행).
첫 실행에서 마감 판정 오류 6건(열린 공고 차단 3, 마감 놓침 3)을 찾아 고쳤다.
규칙 판정의 평가이며, LLM 문장의 품질은 형식(질문 5개·한국어·중국어/일본어 섞임 없음·역량 언급)만 검사하며,
통과하지 못하면 최대 3번 다시 만든다.

## 외부 시연
    docker build -t myops . && docker run -p 8780:8780 myops
가상 자료만 담기며 로그인이 없어 누구나 승인 버튼을 누를 수 있다. 개인 자료 모드는 외부 공개 불가.
[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/KOheejun/myops)

`render.yaml`은 가상 자료 데모를 무료 플랜으로 올리는 설정이다. 무료 플랜은 한동안 접속이 없으면 잠들어 첫 접속이 느리다.
데모: https://myops-demo.onrender.com (2026-12-25 배포, 접속 확인). 가상 자료만 있다.

## 요구사항 상태
2026-12-25 Windows PC에서 테스트·평가·대시보드·공고 실시간 확인 통과(docs/measurements.md).
| # | 항목 | 상태 |
|---|---|---|
| 1 | 예약·이벤트·수동 | 구현·테스트 |
| 2 | 상태 영속화 | 구현·테스트 |
| 3 | 재시도·중복 방지·복구 | 구현·테스트 |
| 4 | 승인 후 외부 작업 | 구현·테스트 (지원 사이트 제출은 사람) |
| 5 | 도구·권한 | 구현·테스트 |
| 6 | 로컬/외부 모델 | 라우터·예산 차단 테스트, 로컬 qwen2.5:7b 호출 확인. 외부 API 미연결 |
| 7 | 로그·비용·지연·성공률 | 구현 |
| 8 | 품질 평가·회귀 | 구현 (규칙 판정 중심) |
| 9 | 대시보드 | 구현 |
| 10 | 외부 배포 | 데모 배포 (Render 무료, 가상 자료) |

## 알려진 한계
- 실시간 확인은 제목과 마감 문구만 본다. 이미지·JS 페이지는 unverified.
- LifeLog Journal 웹앱 코드와는 직접 연동하지 않았다(흐름만 로컬로 이음).
- 대시보드 실행 중 전사가 끝나면 하루 기록 초안을 자동으로 만든다(확정은 승인).
- data/는 개인 정보라 git에서 제외.
