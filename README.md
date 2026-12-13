# kuma-harness

PySide6로 만든 Windows용 로컬 코딩·이미지 생성 앱입니다. Strata와 stable-diffusion.cpp를 필요할 때 시작하고, 모델 전환 시 앱이 실행한 프로세스를 종료해 VRAM을 비웁니다.

## 기능

- Qwen4-35B-A3B Compact, Balanced, Heretic v3 중 선택
- 프로젝트에서 선택한 UTF-8 파일 하나를 첨부하고 코드 수정안을 비교한 뒤 승인 적용
- 파일 적용 전 백업, 대화 복원, 프로젝트 폴더에서 수동 터미널 열기
- WAI Illustrious v17 및 SDXL Turbo 이미지 생성, 해상도와 시드 선택
- 한국어 입력을 Compact가 로컬에서 영문 이미지 태그로 변환

## 시작하기

Windows x64에서 Python 3.14와 아래 런타임을 준비합니다. 엔진, 모델 가중치, 개인 설정은 저장소에 포함되지 않습니다. 런타임이 이미 준비되어 있으면 앱 폴더에서 다음 명령으로 실행합니다.

~~~powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe studio.py
~~~

앱 폴더의 상위 폴더가 기본 런타임 위치입니다. 다른 위치를 사용하려면 환경 변수 KUMA_STRATA_ROOT를 지정하세요.

~~~text
runtime/
  kuma-harness/     이 저장소
  control/
    python/python.exe
    strata.py
  compact.json
  balanced.json
  heretic.json
  Image/
    sd-cli.exe
    sd_xl_turbo_1.0_fp16.safetensors
    waiIllustriousSDXL_v170.safetensors
  Outputs/          실행 중 자동 생성
~~~

[Strata Terminal](https://github.com/Niko1221/Strata)의 Windows 패키지를 control에 풀고 사용하는 GPU 엔진을 설치하세요. 각 모델을 Strata에서 먼저 설정하고, 생성된 serve 프로필 JSON을 위 이름으로 복사하세요. 해당 PC의 모델, 토크나이저, 엔진 경로가 유효해야 합니다. 앱은 127.0.0.1 포트 8080을 사용합니다. 기존 서버가 있으면 종료한 다음 실행하세요.

- [Compact와 Balanced](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata)는 PLE Q4와 함께 준비합니다. 테스트한 설정은 컨텍스트 262144, KV INT8, 병렬 1, MTP와 Vision 꺼짐입니다.
- [Heretic v3 UD-IQ4_XS](https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF)는 별도의 사용자 GGUF 프로필입니다. 두 조각을 Strata에서 준비해야 합니다. 원본 모델 파일을 변경하지 않습니다.
- [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)의 Windows Vulkan 빌드와 동봉 DLL을 Image에 풀고 [SDXL Turbo](https://huggingface.co/stabilityai/sdxl-turbo) 또는 [WAI v17](https://huggingface.co/LyliaEngine/waiIllustriousSDXL_v170)을 준비하세요. 모델별 이용 조건을 확인하세요.

## 사용 및 데이터

Ctrl + Enter로 전송합니다. 코드 대화는 최근 8회와 현재 첨부 파일을 사용합니다. 첨부는 400KB 이내의 UTF-8 파일만 가능합니다. 파일 수정 시 전체 파일을 반환하는 방식이라 긴 파일은 변경점에서 누락을 확인하세요. 모델이 명령을 자동 실행하지 않습니다.

대화는 앱 폴더의 session.json에 평문으로 저장됩니다. 새 대화를 시작하거나 프로젝트를 바꾸면 기존 대화가 초기화됩니다. 이미지와 프롬프트, 백업 파일은 Outputs에 저장됩니다. 개인 자료를 공유할 때는 이 폴더와 로그를 제외하세요.

## 확인

~~~powershell
.\.venv\Scripts\python.exe verify_ui.py -platform offscreen
.\.venv\Scripts\python.exe smoke.py Compact -platform offscreen
.\.venv\Scripts\python.exe smoke.py anime -platform offscreen
~~~

첫 검사는 임시 파일에서 수정안 적용과 백업을 검사합니다. 나머지 검사는 실제 로컬 모델과 GPU를 사용합니다.
