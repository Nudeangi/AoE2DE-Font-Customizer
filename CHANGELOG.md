# Changelog / 변경 이력

## v1.0.3

- Reduce storage usage by losslessly compressing generated in-game BOX/DDS files in Backup and Output. / Backup 및 Output의 인게임 생성 BOX/DDS 무손실 압축으로 저장 용량 절감.
- Preserve original backups, system UI resources, the font generator and existing retention policies. / 원본 백업, 시스템 UI 리소스, 폰트 생성기 및 기존 보관 정책 유지.
- Verify decompressed size and SHA-256 before applying files; extend storage regression tests. / 파일 적용 전 압축 해제 크기 및 SHA-256 검증, 저장 기능 회귀 시험 보강.
- Use a new program folder after restoring originals with the previous version; no backup migration. / 이전 버전에서 원본 복구 후 새 폴더 사용, 기존 백업 이전 미지원.

## v1.0.2

- Match the in-game DDS RGB transfer observed in Sakura Iris's original generator output; keep existing glyph geometry, defaults, and alpha. / 사쿠라 원작 생성 결과의 DDS 색 공간 처리에 맞춤. 기존 글리프 계산·기본값·알파 유지.
- Align game-related terms across ten supported languages with the game strings. / 지원 언어 10개의 게임 관련 용어 통일.
- Reapply retained conversion results without the source font, using existing verified backups and retention limits. / 보관 중인 이전 변환 결과를 원본 폰트 없이 다시 적용. 기존 원본 백업·보관 정책 유지.
- Place the previous-conversion button beside backup management and add a game-status hint in all ten languages. / 이전 변환 결과 불러오기 버튼을 백업 관리 버튼 왼쪽에 배치하고 10개 언어로 현재 상태 확인 안내 문구 추가.

## v1.0.1

- Update Pillow to 13.0.0. / Pillow 13.0.0 업데이트.
- Replace the build-time license filename regex with a linear-time check. / 빌드 시 라이선스 파일명 검사 개선.
- Verify the Pillow version and extend the build smoke test. / Pillow 버전 검증 및 빌드 자동 시험 보강.

- Correct the in-game font option label to Smooth Serif Font. / 인게임 폰트 설정 명칭을 부드러운 세리프 글꼴로 정정.

- Restrict native DLL collection to approved Python locations and use Windows-provided UCRT/API sets. / DLL 수집 경로 검증 및 Windows 기본 UCRT/API Set 사용.

## v1.0.0

- Initial public release. / 최초 공개 버전.
