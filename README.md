# AoE2 DE Font Customizer

An unofficial tool for changing system UI and in-game fonts (TTF/OTF) in Age of Empires II: Definitive Edition, with automatic backup and restoration.

### Usage

1. Download the Windows x64 ZIP from Releases, extract it to a writable local folder and run `AoE2DE_Font_Customizer.exe` (no separate Python installation required).
2. Close the game, check its installation path, select a font, confirm license compliance and apply.
3. Close the game before switching or restoring fonts. Keep `Backup/` and restore originals before game updates or switching program versions.

Windows 10/11 x64, Windows PowerShell 5.1 and .NET Framework WPF are required. Steam reference build: 26272505; compatibility is checked against managed file hashes. The executable is unsigned; Windows SmartScreen or an additional security scan may appear. Verify the release checksum and do not disable security protection.

### Build from source

On Windows x64 with Python 3.13 x64 installed, close the game and run `Build_Windows.cmd`. The ZIP and checksum are generated under `dist/` after the smoke test. Review the actual package, third-party licenses and private build reports before publishing.

---

에이지 오브 엠파이어 II: 결정판의 시스템 UI 및 인게임 폰트(TTF/OTF)를 변경하고 자동 백업 및 원본 복구를 지원하는 비공식 도구입니다.

### 사용 방법

1. Releases에서 Windows x64용 ZIP을 다운로드한 뒤 쓰기 가능한 로컬 폴더에 압축을 해제하고 `AoE2DE_Font_Customizer.exe`를 실행합니다. Python을 별도로 설치할 필요는 없습니다.
2. 게임 종료 후 설치 경로를 확인하고 폰트를 선택한 뒤 라이선스 준수를 확인하고 적용합니다.
3. 폰트 전환 및 복구 전 게임을 종료합니다. `Backup/`을 보관하고 게임 업데이트 및 프로그램 버전 교체 전 원본을 복구합니다.

Windows 10/11 x64, Windows PowerShell 5.1 및 .NET Framework WPF가 필요합니다. Steam 기준 빌드: 26272505 (관리 대상 파일 해시 검사). 서명되지 않은 실행 파일이므로 SmartScreen 경고 또는 추가 보안 검사가 표시될 수 있습니다. 배포 체크섬을 확인하고 보안 기능을 끄지 마세요.

### 소스 빌드

Windows x64에 Python 3.13 x64가 설치된 상태에서 게임을 종료하고 `Build_Windows.cmd`를 실행합니다. 자동 시험 통과 후 `dist/`에 ZIP과 체크섬이 생성됩니다. 공개 전 실제 패키지와 외부 라이선스, 개인 보관용 빌드 보고서를 검토해야 합니다.

## Credits / 제작

- Created by / 제작: **응유**
- Analysis and software development / 분석 및 프로그램 개발: ChatGPT (GPT-6.2)
- Original in-game font generator / 인게임 폰트 생성기 원작: [Sakura Iris](https://github.com/sgjsakura/AOE2DE-FontGenerator/releases) (Copyright © 2020, MIT)

## License / 라이선스

[MIT](LICENSE). Third-party components retain their own licenses ([licenses/](licenses/)). Fonts and game files are not covered by this license. The bundled Microsoft runtime remains subject to its own redistribution terms; see [the Windows runtime notice](licenses/native/Microsoft-Redistribution.txt).

**Windows binary terms:** Before using or redistributing the Windows executable package, read and agree to the [Microsoft component terms](licenses/native/Microsoft-Redistribution.txt). If you do not agree, do not use or redistribute that package. These terms apply only to the Microsoft components, not to the MIT-licensed customizer source.

**Windows 실행 파일 이용 조건:** 실행 파일 패키지를 사용하거나 재배포하기 전에 [Microsoft 구성 요소 이용 조건](licenses/native/Microsoft-Redistribution.txt)을 읽고 동의해야 합니다. 동의하지 않으면 해당 패키지를 사용하거나 재배포하지 마세요. 이 조건은 Microsoft 구성 요소에만 적용되며, 프로그램 소스의 MIT 라이선스는 변경되지 않습니다.

Not an official product of or endorsed by Microsoft, World's Edge or OpenAI. Microsoft, World's Edge 및 OpenAI의 공식 제품이나 인증 프로그램이 아닙니다.
