# 실행 기록

## 2026-12-25 클라우드 컨테이너 (사용자 PC 아님)
| 항목 | 값 |
|---|---|
| 단위 테스트 | 13/13 통과 |
| 실제 공고 입력 (확인 기록 기반) | 5건 모두 승인 대기, 반복 실행해도 5건 유지 |
| 처리 시간 | 5건 약 0.14초 (프로세스 포함, LLM 없음) |
| 비용 | 0원 |
| 실시간 확인 | 네트워크 차단 환경이라 5건 dns → 재시도 대기. 실제 확인은 미검증 |
| 사용자 개입 | 0 (승인 안 함) |
오류율·개선 효과는 실사용 데이터가 생긴 뒤 기록합니다.

## 2026-12-25 전사 흐름 추가
단위 테스트 17/17 통과(클라우드, 가짜 전사기). 실제 GPU 전사·PC 실행은 미검증.

## 2026-12-25 확장
단위 테스트 20/20 통과. 데모 자료로 헤드리스 브라우저에서 승인 → 성공 확인. PC 실행·실제 Notion·Ollama·GPU 전사는 미검증.

## 2026-12-25 평가·연결 확장 (클라우드)
단위 테스트 24/24, 품질 평가 29/29 통과. 첫 평가에서 마감 판정 오류 6건 발견 후 수정.
Docker 빌드, PC 실행, 실제 모델·GPU·Notion은 미검증.

## 2026-12-25 14:06 사용자 PC 실측 (VERIFY.cmd)
| 항목 | 결과 |
|---|---|
| 환경 | Windows 10, Python 3.11.9, RTX 2060 SUPER 8192MiB |
| 단위 테스트 / 품질 평가 | 24/24 (6.5초) / 29/29 통과 |
| 대시보드 | HTTP 200 |
| 공고 실시간 확인 | 5건 승인 대기. 열림 확인 3건, 제목 확인 불가(unverified) 2건 |
| 전사·LectureLens | 도구·venv·.env 존재 확인. 실행은 안 함 |
| Ollama | 설치 안 됨 |

## 2026-12-25 14:37 사용자 PC 실측 (TRIAL.cmd)
| 항목 | 결과 |
|---|---|
| GPU 전사 (faster-whisper large-v3, RTX 2060 SUPER) | 녹음 복사본 462초 → 36초 (모델 로드 포함, 약 12.8배속), 자막 5개. 1건만 측정, 글자 정확도 미측정 |
| 무음 처리 | 42초 녹음 → 21초, 음성 없음 판정 |
| 하루 기록 | 자막 → 초안 생성, 승인 대기 |
| 로컬 모델 (Ollama 0.40.25, qwen2.5:7b) | 면접 질문 생성 32초, 형식 검사 통과. 첫 실행은 37초·질문 5개 형식 실패(2회 중 1회). 내용 품질 미평가 |

## 사용자 PC 추가 실측 (2026-12-25 15:19)
- [전사 1] 상태 succeeded / 음성 462초 / 처리 20초(모델 로드 포함) / 결과 done / 자막 5개
- [하루 기록] 상태 waiting_approval
- [전사 2] 상태 succeeded / 음성 89초 / 처리 12초(모델 로드 포함) / 결과 no_speech / 자막 0개
- [전사 3] 상태 succeeded / 음성 194초 / 처리 60초(모델 로드 포함) / 결과 done / 자막 69개
- [전사 4] 상태 succeeded / 음성 276초 / 처리 10초(모델 로드 포함) / 결과 done / 자막 1개
- [전사 합계] 음성 있는 3건 / 932초 → 90초 (약 10.4배속)
- [로컬 모델 1/3] qwen2.5:7b / 23초 / 형식 검사 {'five_questions': False, 'korean': True, 'mentions_skill': True}
- [로컬 모델 2/3] qwen2.5:7b / 36초 / 형식 검사 {'five_questions': False, 'korean': True, 'mentions_skill': True}
- [로컬 모델 3/3] qwen2.5:7b / 24초 / 형식 검사 {'five_questions': False, 'korean': True, 'mentions_skill': True}
- [Notion] 승인 전 waiting_approval → 승인 후 succeeded / 같은 요청 재제출: 새 실행 안 생김

## 사용자 PC 추가 실측 (2026-12-25 15:29)
- [로컬 모델 1/3] qwen2.5:7b / 27초 / 시도 1회 / 형식 검사 {'five_questions': True, 'korean': True, 'no_chinese_or_japanese': True, 'mentions_skill': True}
- [로컬 모델 2/3] qwen2.5:7b / 27초 / 시도 1회 / 형식 검사 {'five_questions': True, 'korean': True, 'no_chinese_or_japanese': True, 'mentions_skill': True}
- [로컬 모델 3/3] qwen2.5:7b / 25초 / 시도 1회 / 형식 검사 {'five_questions': True, 'korean': True, 'no_chinese_or_japanese': True, 'mentions_skill': True}

## 사용자 PC 추가 실측 (2026-12-25 15:34)
- [로컬 모델 1/3] qwen2.5:7b / 27초 / 시도 1회 / 형식 검사 {'five_questions': True, 'korean': True, 'no_chinese_or_japanese': True, 'mentions_skill': True}
- [로컬 모델 2/3] qwen2.5:7b / 19초 / 시도 1회 / 형식 검사 {'five_questions': True, 'korean': True, 'no_chinese_or_japanese': True, 'mentions_skill': True}
- [로컬 모델 3/3] qwen2.5:7b / 19초 / 시도 1회 / 형식 검사 {'five_questions': True, 'korean': True, 'no_chinese_or_japanese': True, 'mentions_skill': True}
