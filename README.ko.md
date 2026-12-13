# kuma-harness

![kuma-harness](docs/images/banner.jpg)

[English](README.md) | **한국어** | [简体中文](README.zh-CN.md)

Windows에서 로컬 언어 모델로 대화하고 코드를 고치며, Krea 2와 SDXL로 이미지를 만들고 수정하는 PySide6 데스크톱 앱입니다. 모델은 내 PC에서 실행됩니다. 모델을 전환할 때 앱이 실행한 엔진을 종료해 GPU 메모리를 비웁니다.

화면은 한국어, 영어, 중국어(간체)를 지원합니다.

![파일을 수정하기 전에 확인을 요청하는 대화 화면](docs/images/chat-ko.png)

![여우에 빨간 목도리를 두른 이미지 스튜디오 화면](docs/images/image-ko.png)

### 문장으로 이미지 만들기

| 한국어로 입력하고 앱에서 번역 | 사진 같은 풍경, 22초 |
|---|---|
| ![비 오는 골목의 라면 가게와 우산을 쓴 검은 고양이](docs/images/krea-ramen.jpg) | ![해 질 녘 얼어붙은 호숫가의 통나무집](docs/images/krea-cabin.jpg) |

### 원하는 부분만 바꾸기

| 원본 | “여우 목에 빨간 털목도리를 둘러줘” | “배경을 눈 내린 숲으로 바꿔줘” |
|---|---|---|
| ![도자기 여우 원본](docs/images/krea-fox.jpg) | ![빨간 목도리를 두른 같은 여우](docs/images/krea-fox-scarf.jpg) | ![눈밭에 있는 같은 여우](docs/images/krea-fox-snow.jpg) |

배너, 라면 가게, 통나무집, 여우는 RTX 5070 12GB에서 Krea 2로 만들었습니다. 여우 수정은 같은 뜻의 영어로 요청했습니다.

### Blender에서 모델링하기

![세로 살대 등받이가 있는 나무 의자](docs/images/chair.png)

요청 한 번으로 Qwen4 Compact가 만든 의자입니다. 조명과 렌더링은 Blender에서 따로 했습니다.

**이미 설치했다면 바탕화면의 kuma-harness를 두 번 클릭하세요.** 새로 설치하는 분은 아래 순서대로 진행하세요.

## 1. 설치하기

1. [최신 소스 ZIP 다운로드](https://github.com/ggk1035/Kuma-Harness/archive/refs/heads/main.zip)를 누릅니다. 저장소의 **Code → Download ZIP**으로 받아도 됩니다.
2. ZIP을 **모두 압축 풀기**로 해제하고 Install.cmd가 있는 폴더를 엽니다.
3. **Install.cmd**를 두 번 클릭합니다. Python을 따로 설치할 필요는 없습니다. 처음에는 인터넷이 필요합니다.
4. 창에 **Installed**가 보이면 바탕화면에서 **kuma-harness**를 실행합니다.
5. 처음에는 모델 목록이 비어 있습니다. **모델 추가 → 파일 추가**로 아래에서 설명하는 모델을 등록하세요.

지원 환경은 Windows 11 x64, Vulkan을 지원하는 최신 그래픽 드라이버입니다. 설치 프로그램은 curl.exe와 tar.exe를 사용합니다. Python 3.14.5, PySide6, 모니터링 라이브러리, llama.cpp 및 stable-diffusion.cpp Windows Vulkan 엔진을 내려받아 SHA-256을 확인한 후 현재 사용자 폴더에 설치합니다. 관리자 권한은 필요하지 않습니다. 모델 가중치는 포함하지 않습니다.

바로가기가 보이지 않으면 **Win + R**을 누른 뒤 아래 경로를 입력합니다.

~~~text
%LOCALAPPDATA%\kuma-harness\kuma-harness.cmd
~~~

## 2. 첫 모델 추가하기

모델은 신뢰하는 배포처에서 받으세요. 각 모델의 라이선스와 이용 조건을 확인하고 계속 사용할 폴더에 저장하세요. 등록 시 원본 경로를 기억하므로 파일을 옮긴 경우 등록을 해제하고 다시 추가합니다. **등록 해제**는 원본을 삭제하지 않습니다.

| 하고 싶은 일 | 준비할 파일 | 설정 |
|---|---|---|
| 대화 및 코딩 | 언어 모델 GGUF | 처음에는 8,192 토큰을 권장합니다. |
| 일러스트 | SDXL 전체 체크포인트 .safetensors | 일반 SDXL은 24단계, Turbo는 4단계를 선택합니다. |
| 문장으로 이미지 생성, 이미지 수정 | Krea 2 Turbo와 편집용 LoRA | [파일 5개](#krea-2로-이미지-만들기와-수정하기)가 필요합니다. 비상업용으로만 쓸 수 있습니다. |
| 더 큰 Qwen4 모델 | Compact, Balanced, Heretic v3 | [앱에서 받습니다](#qwen4-모델과-strata). NVIDIA GPU가 필요합니다. |

### 앱에서 모델 받기

**모델 추가 → 모델 받기**에서 이 앱으로 시험한 모델을 바로 받을 수 있습니다. 파일은 각 배포처에서 받아 SHA-256으로 확인한 뒤 모델 목록에 추가합니다. 받는 동안 앱을 계속 쓸 수 있고, 멈췄다가 이어받을 수 있습니다. 여러 개를 누르면 차례로 받습니다.

![모델 받기 창](docs/images/models-ko.png)

| 모델 | 크기 | 용도와 라이선스 |
|---|---|---|
| Strata | 0.8 GB | Qwen4 모델용 엔진, 모델과 함께 설치 · MIT, NVIDIA CUDA와 Microsoft 런타임 포함 |
| Qwen2.5 0.5B | 0.5 GB | 설치 확인용 작은 대화 모델 · Apache-2.0 |
| Compact | 23.0 GB | Qwen4 대화와 코딩 · Apache-2.0 |
| Balanced | 34.2 GB | Qwen4 대화와 코딩, RAM을 많이 사용 · Apache-2.0 |
| Qwen4 Vision | 0.9 GB | Qwen4 모델의 이미지 보기 · Apache-2.0 |
| Heretic v3 | 32.0 GB | 거절을 줄인 Qwen4 변형, 변환에 21GB가 더 필요 · Apache-2.0 |
| WAI Illustrious v17 | 6.9 GB | 애니 이미지 · 기반 모델 조건도 확인 |
| SDXL Turbo | 6.9 GB | 빠른 이미지 · 상업적 이용은 조건 있음 |
| Krea 2 | 11.5 GB | 이미지 만들기와 말로 수정 · 비상업용만 가능 |

**Compact**와 **Balanced**는 11.5GB 파일을 함께 쓰므로 두 번째 모델은 그만큼 덜 받습니다. 사용하기 전에 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에서 라이선스를 확인하세요.

### Qwen4 모델과 Strata

Compact, Balanced, Qwen4 Vision, Heretic v3는 별도 오픈소스 엔진인 [Strata](https://github.com/Niko1221/Strata)로 실행합니다. 이 중 하나를 처음 받을 때 앱이 공식 배포본 Strata 0.1.79도 설치하고, Strata의 설치 도구로 모델을 준비합니다. 따로 설정할 것은 없습니다. 파일이 이미 있으면 **준비하기**를 누르세요.

- GTX 10 이상의 NVIDIA 그래픽카드와 576.02 이상의 드라이버가 필요합니다. 그래픽카드에 맞춰 CUDA 13 또는 CUDA 12 엔진을 고릅니다. AMD나 Intel은 Strata를 직접 설치한 뒤 [아래 설명](#선택-설치--기존-strata-사용자)을 참고하세요.
- 엔진은 Strata가 기본으로 찾는 `%LOCALAPPDATA%\Strata\components`에 설치하며 1.2~2.3GB를 차지합니다. 나머지는 앱의 런타임 폴더에 둡니다. 이미 있는 Strata나 실행 프로필은 덮어쓰지 않습니다.
- RTX 5070 12GB, RAM 32GB에서 다운로드를 빼고 엔진 설치와 네 항목 준비에 약 3분이 걸렸습니다. 대화 모델 세 개 모두 글 질문과 사진 질문에 답했습니다. CUDA 12 엔진은 시험하지 않았습니다.
- RAM 32GB에서는 Balanced와 Heretic v3가 빠듯합니다. 먼저 다른 프로그램을 닫으세요.

### 첫 대화

1. 설치 확인용으로 [Qwen2.5 0.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/main)의 **qwen2.5-0.5b-instruct-q4_k_m.gguf** 파일을 받습니다. 작은 모델이라 복잡한 코딩에는 더 큰 코딩용 모델을 권장합니다.
2. 상단 **모델 추가 → 파일 추가**에서 GGUF를 선택하고 표시 이름과 컨텍스트를 확인한 뒤 **등록하고 선택**을 누릅니다.
3. **코드 · 대화**에서 질문을 입력하고 **Ctrl + Enter**를 누릅니다. 첫 요청 때 모델을 로드합니다.

분할 GGUF는 모든 조각을 같은 폴더에 두세요. 형식 확인을 통과해도 엔진이 지원하지 않는 아키텍처나 양자화 방식은 실행되지 않을 수 있습니다. 컨텍스트는 모델 한도와 실제 메모리에 맞춰 선택하세요.

### 파일과 이미지 첨부하기

입력창 아래 **첨부**를 누르거나, 파일을 창 아무 곳에나 끌어 놓거나, Ctrl + V로 붙여 넣습니다.

- **텍스트 파일**(코드, CSV, 로그, Markdown 등)은 모든 대화 모델에서 쓸 수 있습니다. ×를 누를 때까지 첨부된 상태로 남아 질문마다 함께 보냅니다. 파일 이름 옆의 **수정**을 누르면 그 폴더를 프로젝트로 열고 수정안을 만들 수 있습니다.
- **폴더**를 놓으면 프로젝트로 엽니다.
- **PDF와 오피스 문서**는 읽을 수 없습니다. 텍스트로 저장하거나 화면을 캡처해 첨부하세요.
- 첨부하지 못한 파일은 입력창 위에 이유를 표시합니다.

이미지는 조건이 다릅니다. 이미지를 분석하려면 **모델 받기**에서 Qwen4 모델과 **Qwen4 Vision**을 받아야 합니다. 기본 설치에서 일반 GGUF만 등록한 경우에는 텍스트만 사용할 수 있습니다.

1. **코드 · 대화**에서 Vision을 준비한 Compact, Balanced 또는 Heretic v3를 선택합니다.
2. 위 방법으로 이미지를 첨부합니다. Windows에서 Win + Shift + S로 캡처한 다음 입력창에서 Ctrl + V를 눌러도 됩니다.
3. 썸네일의 ×로 잘못 첨부한 사진을 제거합니다. 예를 들어 “이 스크린샷에서 오류 원인을 찾아줘”라고 입력하고 Ctrl + Enter로 전송합니다. 질문을 생략하면 사진 설명을 요청합니다.

한 번에 최대 4장까지 지원합니다. PNG, JPG, BMP, WebP를 읽고 긴 변을 최대 1280픽셀로 줄입니다. 작은 글씨는 필요한 부분만 캡처하세요. 첫 이미지 요청에서 Vision용 엔진을 다시 로드할 수 있습니다. 이미지 자체는 하네스의 대화 기록에 저장하지 않으므로 다음 질문에서 필요하면 다시 첨부하세요. 답변에 포함된 사진 내용과 질문은 대화 기록에 남습니다.

### 첫 이미지

1. 예를 들어 [SDXL Turbo](https://huggingface.co/stabilityai/sdxl-turbo/tree/main)의 **sd_xl_turbo_1.0_fp16.safetensors**를 받습니다.
2. **모델 추가 → 파일 추가**에서 파일을 선택하고 **Turbo**로 등록합니다. [WAI Illustrious v17](https://huggingface.co/LyliaEngine/waiIllustriousSDXL_v170)은 일반 SDXL로 등록합니다. LoRA, 단독 VAE, 분리된 UNet 파일은 지원하지 않습니다.
3. **이미지 스튜디오**에서 모델과 해상도를 확인합니다. 영어로 `a blue teapot on a wooden table, soft daylight`를 입력하고 **생성하기**를 누릅니다.
4. **결과 폴더**에서 PNG와 설정을 확인합니다. 왼쪽의 최근 이미지를 누르면 크게 보여 줍니다. **설정 불러오기**를 누르거나 더블클릭하면 저장된 프롬프트와 시드, 해상도 등을 다시 불러옵니다. 옆의 휴지통 버튼이나 Delete 키를 누르면 이미지와 설정 파일을 Windows 휴지통으로 옮깁니다.

**생성 설정** 옆 **저장**을 누르면 다음 실행에도 이미지 모델, 해상도, 시드, 제외할 내용, 자동 번역, 수정 강도와 LoRA를 사용합니다. 저장 옆 **↶** 버튼으로 되돌릴 수 있습니다. 프롬프트와 기준 이미지는 기본값에 포함되지 않습니다.

해상도 목록에서 일반 SDXL은 21개, Turbo는 8개를 선택할 수 있습니다. 직접 1344x768처럼 입력하거나 ⇄ 버튼으로 가로와 세로를 바꾸세요. 두 값 모두 64 이상인 8의 배수여야 합니다. 160만 픽셀을 초과하면 메모리 사용 경고가 표시됩니다.

대화 요청은 이미지로 자동 전환되지 않습니다. **한국어 자동 번역**은 한국어와 중국어 프롬프트를 영어로 바꿉니다. Compact가 등록돼 있으면 이를 우선 사용하고, 없으면 선택한 대화 모델을 사용합니다. 언어 모델이 없다면 번역을 끄고 영어로 작성하세요. 직접 만든 영문 프롬프트를 붙여 넣어도 됩니다.

### 이미지를 바탕으로 수정하기

WAI Illustrious 같은 **일반 SDXL** 모델에서 사용할 수 있습니다. Turbo를 선택한 상태에서 이미지를 고르면 수정할 수 있는 모델로 자동 전환합니다.

1. **현재 이미지** 또는 **파일 선택**을 누릅니다. Ctrl + V로 붙여 넣거나 창에 파일을 끌어 놓아도 됩니다.
2. 바꿀 부분만 쓰지 말고 **완성된 모습 전체**를 설명합니다. 예: `1girl, blue hair, school uniform, night city`
3. **변경 강도**를 조절합니다. 낮추면 원본에 가깝고 높이면 크게 바뀝니다. 기본값은 55%입니다.
4. **수정하기**를 누릅니다. 결과는 새 파일로 저장하며 원본은 바꾸지 않습니다.

해상도는 원본 비율에 맞춰 자동으로 선택합니다. 직접 다른 비율로 바꾸면 가운데를 기준으로 잘립니다. 그림 전체를 다시 그리는 방식이므로 지정한 부분만 바꾸는 기능은 아닙니다.

### 고급 이미지 설정

이미지 스튜디오 설정에서 **고급 설정**을 엽니다. 바꾸기 전에는 모두 자동이거나 꺼져 있습니다.

- **스텝, CFG, 샘플러, 스케줄러, 한 번에 만들 장수**로 결과를 세밀하게 조절합니다. CFG는 일반 SDXL 모델에만 적용됩니다.
- **LoRA → 추가**로 `.safetensors` LoRA를 등록합니다. 고른 모델에 맞는 LoRA만 목록에 나오며, 최대 3개까지 함께 씁니다.
- **고해상도 보정**은 더 큰 크기로 다시 그립니다. **완성 후 확대**는 완성된 이미지를 Real-ESRGAN으로 키웁니다. 처음 쓸 때 85MB를 받습니다.
- **바꿀 부분 칠하기**는 WAI 같은 일반 SDXL 모델로 이미지를 수정할 때 나옵니다. 칠한 부분만 다시 그립니다.

Krea 2로 말해서 수정할 때는 **완성 후 확대**만 적용됩니다.

### Krea 2로 이미지 만들기와 수정하기

**Krea 2**는 문장으로 설명한 이미지를 만듭니다. 이미지를 넣으면 요청한 부분만 바꾸고 나머지는 그대로 둡니다. 수정 기능은 Krea 2 Turbo에 개인이 만든 편집용 LoRA를 더한 비공식 방식이라, 편집 전용 모델보다 결과가 고르지 않을 수 있습니다.

> **비상업용으로만 쓸 수 있습니다.** 편집용 LoRA는 개인적, 비상업적 용도에만 무료입니다. 상업적으로 쓰려면 제작자의 허가가 필요합니다. [LoRA 라이선스](https://huggingface.co/conradlocke/krea2-identity-edit/blob/main/LICENSE_V2.md)와 [Krea 2 Community License](https://huggingface.co/conradlocke/krea2-identity-edit/blob/main/LICENSE.pdf)를 확인하세요. 실제 인물의 성적인 이미지나 속이기 위한 이미지를 만드는 데 쓰지 마세요.

1. **모델 추가 → 모델 받기 → Krea 2**에서 받습니다. 직접 넣으려면 설치 폴더의 **Image** 폴더 안에 **krea2** 폴더를 만들고(기본 위치 `%LOCALAPPDATA%\kuma-harness\Image\krea2`) 아래 파일 5개를 넣습니다. 합계 약 11GB이며 파일 이름은 바꾸지 마세요.

| 파일 | 크기 | 받는 곳 |
|---|---|---|
| krea2_turbo-Q4_K_M.gguf | 7.0 GB | [vantagewithai/Krea-2-Turbo-GGUF](https://huggingface.co/vantagewithai/Krea-2-Turbo-GGUF/tree/main) |
| krea2_general_edit_v2_r64.safetensors | 0.4 GB | [conradlocke/krea2-identity-edit](https://huggingface.co/conradlocke/krea2-identity-edit/tree/main) |
| Qwen3VL-4B-Instruct-Q4_K_M.gguf | 2.3 GB | [Qwen/Qwen3-VL-4B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/tree/main) |
| mmproj-Qwen3VL-4B-Instruct-F16.gguf | 0.8 GB | [Qwen/Qwen3-VL-4B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/tree/main) |
| wan_2.1_vae.safetensors | 0.2 GB | [Comfy-Org/Wan_2.1_ComfyUI_repackaged](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/tree/main/split_files/vae) |

2. 앱에서 받았으면 바로, 직접 넣었으면 앱을 다시 시작한 뒤 이미지 스튜디오의 모델 목록에 **Krea 2**가 나타납니다. 빠진 파일이 있으면 **모델 추가** 창에 이름이 표시됩니다.
3. 새로 만들려면 원하는 장면을 설명하고 **생성하기**를 누릅니다. 그림 속에 넣을 글자는 따옴표로 묶으세요. 예: `작은 카페 앞에 "KUMA CAFE"라고 쓴 칠판, 아침 햇살, 사진`
4. 수정하려면 이미지를 고르고 바꿀 부분과 그대로 둘 부분을 말합니다. 예: `여우 목에 빨간 목도리를 둘러줘. 나머지는 그대로 둬.`
5. **수정하기**를 누릅니다. 결과는 새 파일로 저장합니다.

한국어로 요청할 때는 **한국어 자동 번역**을 켜 두세요. 번역하지 않으면 간단한 요청은 통하지만 일부 단어를 잘못 알아듣습니다. 시험에서는 배경과 색 바꾸기, 물건 넣기와 지우기, 간판에 영어 글자 넣기가 잘 되었습니다. RTX 5070 12GB, RAM 32GB에서 생성은 1024 × 1024에 22초, 1536 × 1024에 29초가 걸렸습니다. 수정은 1024 × 1024 한 장에 54~72초, 번역을 포함하면 98초가 걸렸고 GPU 메모리를 거의 다 사용했습니다. 먼저 게임 등 GPU를 쓰는 프로그램을 닫으세요. 해상도는 가로와 세로 모두 16의 배수여야 합니다.

## 파일 권한과 프로그램 연결

채팅 입력창 아래의 **도구**를 켜면 대화 모델이 허용한 파일 작업과 연결한 프로그램을 직접 사용합니다.

### 파일 읽기, 수정, 만들기

![파일 접근 설정](docs/images/access-ko.png)

일반 설정과 도구·권한은 각 창의 **설정 저장**을 눌러야 적용됩니다. 창을 닫고 변경을 버리면 기존 설정을 유지합니다. 시작 모델과 언어는 다음 실행부터 적용됩니다.

**도구와 권한 → 파일 접근**에서 읽기, 수정, 만들기를 각각 **허용**, **실행 전에 묻기**, **차단** 중에서 고릅니다. 처음에는 읽기만 허용하고 수정과 만들기는 묻습니다.

- 열어 둔 프로젝트와 직접 추가한 폴더에서만 작동합니다.
- 묻기로 설정하면 바뀌는 내용을 대화에서 보여 준 뒤 실행합니다. 원본은 Outputs에 백업하고, 마지막 수정은 **적용 취소**로 되돌릴 수 있습니다.
- 파일을 삭제하는 기능은 없습니다. .env, 키, 인증 정보로 보이는 파일과 Git 내부 파일은 항상 차단합니다.

이 설정은 앱의 파일 도구에 적용됩니다. 따로 추가한 MCP 서버는 내 권한으로 실행되므로 이 제한을 받지 않습니다.

### 채팅에서 이미지 만들기

1. **도구와 권한 → 이미지 만들기**에서 **사용**을 켭니다. 처음에는 꺼져 있습니다. **설정 저장**을 누릅니다.
2. 기본 이미지 모델을 고르고, 입력창 아래의 **도구**를 켠 뒤 `나무 탁자 위 파란 찻주전자 이미지를 만들어줘`처럼 요청합니다.
3. 프롬프트를 확인하고 **실행**을 누릅니다. 이미지는 채팅과 이미지 스튜디오의 결과 목록에 나타납니다. 이어서 `찻주전자를 빨간색으로 바꿔줘`처럼 수정을 요청할 수 있습니다.

이미지를 만드는 동안 대화 모델을 내렸다가 다시 불러옵니다. RTX 5070 12GB에서 한 장에 약 1~1분 30초 걸렸습니다. 답변 하나에 최대 4장까지 만들고, 채팅에서 하는 수정은 Krea 2를 사용합니다.

### Blender와 다른 프로그램 (MCP)

도구 호출을 지원하는 모델이 필요하며, Strata Qwen4에서 확인했습니다.

#### Blender

1. [Blender](https://www.blender.org/download/)를 설치합니다.
2. 왼쪽 **도구와 권한 → Blender 추가 → 설정 저장 → 설치**를 누릅니다. 인터넷이 필요합니다. [MCP for Blender](https://github.com/ahujasid/mcp-for-blender)와 Blender 애드온을 설치합니다.
3. **Blender 열기**를 누르고, 감지되면 **연결하기**를 누릅니다.
4. 채팅 입력창 아래의 **도구**를 켜고 “나무 의자를 모델링해 줘”처럼 요청합니다.

모델이 실행하려는 코드는 대화에 표시되며 **실행**을 눌러야 적용됩니다. **이번 답변은 모두 허용**을 누르면 그 답변이 끝날 때까지 묻지 않습니다. Vision이 준비된 Qwen4는 Blender 화면을 보고 결과를 확인합니다. 답변마다 처음 바꾸기 전에 장면 사본을 Outputs에 저장하며 최근 10개를 보관합니다. 중요한 작업은 직접 저장해 두세요.

사용 통계 전송은 끄고, 파일·인터넷·다른 프로그램에 접근하는 코드를 막는 안전 모드는 켠 상태가 기본값입니다. 안전 모드는 위험을 줄이지만 완전히 막지는 못하므로 코드를 확인하세요. 유료 생성 및 외부 에셋 검색 도구는 꺼져 있으며 도구 목록에서 켤 수 있습니다.

#### 다른 MCP 서버

**서버 추가**에서 실행 명령을 입력하거나 mcpServers JSON을 붙여 넣습니다. 이 PC에서 실행하는 stdio 방식만 지원합니다. 서버는 내 권한으로 실행되므로 신뢰하는 것만 추가하세요. 설정은 환경 변수를 포함해 Harness/mcp.json에 평문으로 저장됩니다. **목록에 반영 → 설정 저장**을 누른 후 연결하세요.

## 3. 코드 검토와 수정

- **Ctrl + O**로 프로젝트를 열고 파일명을 검색합니다. Ctrl 또는 Shift로 여러 파일을 선택할 수 있습니다. 선택한 파일은 검색어와 맞지 않아도 목록에 계속 보입니다. 목록은 5,000개까지 표시하므로 더 큰 프로젝트는 하위 폴더를 여세요. 프로젝트를 열어도 대화는 이어집니다.
- 첨부 파일은 UTF-8 또는 CP949(EUC-KR) 텍스트이며 합계 400KB까지입니다. 수정안은 원본 인코딩으로 저장합니다. 모델의 실제 컨텍스트가 더 작을 수 있습니다. 최근 8회 대화와 현재 선택한 파일을 모델에 보냅니다.
- **수정안**을 켜면 기본 파일 하나의 수정안을 요청합니다. 나머지 파일은 참고용입니다. **변경 검토**에서 삭제된 줄과 추가된 줄을 확인합니다. 전체 파일 교체 방식이므로 긴 파일의 누락을 확인하세요.
- 승인하면 원본을 Outputs에 백업합니다. 같은 프로젝트에서 마지막 적용 이후 파일이 바뀌지 않았다면 **적용 취소**로 되돌립니다. 터미널에서 명령은 사용자가 직접 실행합니다.
- **중지**를 누르면 그때까지의 답변을 남기고 모델은 메모리에 유지합니다. 멈추지 않으면 한 번 더 눌러 모델을 종료합니다. 중지했거나 잘린 답변은 **이어서 작성**으로 계속합니다.
- 앱을 닫으면 보내지 않은 글을 저장했다가 다음 실행 때 복원합니다. 첨부한 파일과 이미지, 적용하지 않은 수정안은 저장하지 않습니다.
- **Ctrl + N**으로 새 대화를 시작합니다. 이전 대화는 **대화 기록**에서 다시 엽니다. 여러 개를 선택해 **삭제**하면 휴지통으로 옮기고, 휴지통에서 복원하거나 **영구 삭제**할 수 있습니다. 왼쪽 최근 대화는 옆의 휴지통 버튼으로 바로 삭제하고, 마우스 오른쪽 버튼으로 고정하거나 이름을 바꿉니다. 대화 복원 시 첨부 파일은 다시 선택하세요.

## 4. 설정과 성능 분석

**설정**에서 RAM·VRAM, 활성 페이지 파일과 Windows에 저장된 설정을 비교하고 언어, 시작 모델, 갱신 간격을 지정합니다. 처음에는 Windows 언어를 따릅니다. 바꾸려면 **Language · 언어 · 语言**에서 고르고 저장한 뒤 안내에 따라 다시 시작하세요. 기존 대화 내용은 그대로입니다. 앱은 Windows 가상 메모리 설정을 변경하지 않습니다.

![사용 통계 화면 예시 · 테스트 데이터](docs/images/usage-ko.png)

**한눈에 보기**에는 모델 사용량, 일별 추이, 모델별 비교와 실시간 CPU·GPU·RAM·VRAM 그래프, 드라이브 사용률이 함께 표시됩니다. 작은 창에서는 **모델 사용량** 탭에서 표의 전체 열을 볼 수 있습니다.

**사용 통계** 또는 **Ctrl + Shift + U**에서 기간과 모델을 고릅니다. 그래프 메뉴에서 호출 수, 토큰, 생성 속도(t/s), 첫 응답 시간, 이미지 수와 장당 시간을 전환하세요. 왼쪽은 일별 추이, 오른쪽은 모델 또는 작업별 상위 5개입니다. 그래프에 마우스를 올리면 수치를 볼 수 있습니다. 아래 표의 제목을 누르면 정렬됩니다.

통계는 업데이트 후 완료한 모델 호출부터 Harness/usage.sqlite3에 로컬로 기록합니다. 도구 대화 한 번에 여러 모델 호출이 발생할 수 있습니다. 입력 토큰에는 캐시 재사용분이 포함됩니다. 생성 속도는 서버가 제공한 디코딩 시간으로 가중 평균하며, 누적 시간은 모델 호출과 이미지 생성에 걸린 시간입니다. 측정되지 않은 값은 —로 표시합니다. 프롬프트, 답변, 파일 내용과 이미지는 통계에 기록하지 않습니다.

**사용 통계 → 성능 분석** 또는 **Ctrl + Shift + M**으로 최근 60초의 CPU, GPU, RAM, VRAM과 드라이브별 저장 공간, 물리 디스크 읽기·쓰기 속도를 확인합니다. PC 전체 기준입니다. GPU 수치는 NVIDIA NVML의 첫 번째 장치를 사용합니다. 지원하지 않는 장치는 값이 비어 있을 수 있습니다.

## 선택 설치 · 기존 Strata 사용자

앱에서 Qwen4 모델을 받았다면 이 설정은 필요 없습니다. [Strata Terminal](https://github.com/Niko1221/Strata)을 이미 구성했다면 앱 실행 전 사용자 환경 변수 **KUMA_STRATA_ROOT**를 아래 구조의 런타임 폴더로 지정할 수 있습니다. 기본 설치의 런타임 위치는 %LOCALAPPDATA%\kuma-harness입니다. 다른 위치를 지정하면 모든 엔진과 Outputs가 해당 위치를 기준으로 동작합니다.

~~~text
runtime/
  control/strata.py
  control/python/python.exe
  balanced.json
  compact.json
  heretic.json
  llama/llama-server.exe
  Image/sd-cli.exe
  Outputs/
~~~

Strata에서 먼저 모델별 실행을 확인한 뒤 각 serve 프로필 JSON을 위 이름으로 복사하세요. 프로필에 기록된 엔진, 모델, 토크나이저 경로가 유효해야 합니다. 출처가 불분명한 실행 프로필을 사용하지 마세요.

- [Compact와 Balanced](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata)는 각각 별도 팩입니다. 기준 balanced.json과 PLE Q4가 있다면 모델 추가에서 같은 구조의 Qwen4-35B-A3B Compact, Balanced, Ultra 팩을 등록할 수 있습니다. PLE Q4 파일은 팩 폴더 또는 런타임 루트에 둡니다.
- [Heretic v3 UD-IQ4_XS](https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF)는 별도 배포 모델입니다. 기존 Compact와 Balanced는 변경되지 않습니다. Strata에서 사용자 GGUF로 준비한 프로필을 heretic.json으로 사용합니다.
- 256K 설정은 충분한 메모리와 호환 모델이 필요합니다. 한 PC에서의 동작이 모든 PC에서 보장되지는 않습니다.

### Strata Qwen4 Vision 준비

Compact와 Balanced는 [Vision 파일](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata/tree/main)에서 **Qwen4-35B-A3B-Vision.strata**를 받아 런타임 루트에 놓습니다. 앱은 이미지가 포함된 요청에서 CPU Vision 설정을 사용합니다. 원본 프로필과 텍스트 전용 모델은 그대로 둡니다.

Heretic v3의 Strata GGUF 프로필은 --native 인수와 호환되는 strata-vision.exe, mmproj-Qwen4-35B-A3B-Vision.gguf가 필요합니다. Strata 엔진 패키지에서 strata-vision.exe를 런타임 루트에 준비하고, 해당 루트에서 다음 명령으로 Vision 파일을 변환할 수 있습니다. Strata Terminal 0.1.79의 변환 도구를 사용해 확인했습니다.

~~~powershell
.\control\python\python.exe .\control\tools\qwen4_vision_strata_to_gguf.py --strata .\Qwen4-35B-A3B-Vision.strata --out .\mmproj-Qwen4-35B-A3B-Vision.gguf
~~~

선택 사항으로 런타임 루트의 vision-options.json에 모델별 ram_reserve_mib를 지정할 수 있습니다. 예를 들어 {"balanced":{"ram_reserve_mib":22000}}은 기존 --ram-reserve-mib 값이 있는 Balanced 프로필에서 이미지 전용 예약값만 바꿉니다. Heretic의 --native 프로필에는 vram_reserve_mib와 prefill을 같은 방식으로 지정할 수 있습니다. PC의 가용 메모리에 따라 조정하세요.

RTX 5070 12GB와 RAM 32GB 환경에서 Compact는 한 장, Balanced와 Heretic v3는 두 장의 단색 이미지로 응답을 확인했습니다. 이미지와 256K 장문을 동시에 처리하는 테스트는 진행하지 않았습니다. 재현하려면 해당 프로필을 준비하고 python tests/test_vision.py Compact 또는 python tests/test_vision.py Balanced pair를 실행하세요.

## 업데이트, 개인 데이터, 삭제

앱을 종료하고 새 ZIP의 Install.cmd를 실행하면 기본 설치 위치의 코드와 엔진을 갱신합니다. 사용자 파일은 따로 백업하세요. **기존 개발용 설치를 쓰는 경우** 별도 설치를 실행하면 같은 이름의 바탕화면 바로가기가 새 설치를 가리킬 수 있습니다.

- 기본 설치의 Harness 폴더에 대화(session.json, chats), 보내지 않은 글(session-draft.json), 모델 경로(models.json), 실행 로그가 평문으로 저장됩니다. Outputs에는 이미지, 프롬프트와 파일 백업이 저장됩니다. 외부 공유 전 내용을 확인하세요.
- 앱이 실행한 모델 서버는 127.0.0.1:8080을 사용합니다. 같은 PC의 다른 프로세스도 접근할 수 있습니다.
- 제거할 때는 앱을 종료하고 필요한 결과, 백업, 모델을 먼저 보존한 뒤 설치 폴더와 바로가기를 삭제하세요. 언어, 기본 모델, 갱신 간격은 사용자별 Qt 설정에 남을 수 있습니다.

## 문제가 생기면

| 증상 | 확인할 내용 |
|---|---|
| 설치 중 다운로드 실패 | 인터넷 연결을 확인하고 Install.cmd를 재실행합니다. 검증된 캐시는 재사용합니다. |
| 앱 시작 실패 또는 DLL 누락 | [Microsoft Visual C++ 런타임 x64](https://aka.ms/vs/17/release/vc_redist.x64.exe)와 그래픽 드라이버를 확인하세요. |
| 모델 로딩 실패 | 상태 표시줄의 **로그 열기**를 누르거나 Harness/model.log 또는 image.log를 확인합니다. 메모리가 부족하면 컨텍스트나 해상도를 낮춥니다. Strata Balanced는 여유 RAM이 많이 필요하므로 다른 프로그램을 닫고 다시 시도하세요. |
| 8080 포트 사용 중 | 별도로 실행한 모델 서버를 종료하고 다시 시도합니다. |
| 등록한 모델을 찾지 못함 | 원본 파일이 이동됐는지 확인하고 현재 경로로 재등록합니다. |

## 개발자용

폴더 구성은 다음과 같습니다.

| | |
|---|---|
| `studio.py` | 앱 창과 시작 파일 |
| `src/` | 나머지 코드, 번역, Krea 2 수정 스크립트 |
| `tests/` | 테스트. `run_all.py`는 모델 없이 되는 것을 모두 실행 |
| `setup/` | 설치 스크립트와 받을 파일 목록 |
| `docs/` | 설명서 이미지 |

Windows x64, Python 3.14에서 아래처럼 실행할 수 있습니다. 소스 실행에서는 저장소 상위 폴더가 기본 런타임입니다. 설치된 엔진을 재사용하려면 KUMA_STRATA_ROOT를 지정하세요.

~~~powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:KUMA_STRATA_ROOT = "$env:LOCALAPPDATA\kuma-harness"
.\.venv\Scripts\python.exe studio.py
~~~

tests/test_monitor.py는 실제 Windows 성능 정보를 조회합니다. tests/test_library.py에 모델 파일 경로를 인수로 주면 해당 엔진과 모델을 사용해 실제 추론을 검사합니다. tests/verify_ui.py와 tests/test_workspace.py는 UI와 파일 변경 흐름을 확인합니다. 화면 문구는 소스에 한국어로 쓰고 영어와 중국어는 src/translations.json에 둡니다. 빠진 번역은 tests/test_lang.py가 찾습니다.

## 라이선스와 저작권

kuma-harness 코드는 [MIT 라이선스](LICENSE)로 배포합니다. Copyright (c) 2026 ggk1035. 저작권 표시와 허가 문구를 남기면 상업적 용도를 포함해 사용, 수정, 배포할 수 있으며 보증은 제공하지 않습니다.

이 라이선스는 저장소에 있는 파일에만 적용됩니다.

- **외부 프로그램:** PySide6(LGPL-3.0), llama.cpp(MIT), stable-diffusion.cpp(MIT), MCP for Blender(GPL-3.0-or-later) 등은 저장소에 포함하지 않고 각 배포처에서 내려받으며, 각자의 라이선스를 따릅니다. 전체 목록은 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.
- **모델:** 모델 가중치는 포함하지 않습니다. 모델마다 조건이 다르고 상업적 이용이나 재배포가 제한될 수 있으므로 배포 페이지를 확인하세요.
- **입력과 결과물:** 사용할 권리가 있는 이미지, 코드, 문서만 입력하세요. 생성 결과에는 오류가 있거나 타인의 저작물, 상표, 초상과 비슷한 내용이 있을 수 있습니다. 공개하거나 판매하기 전에 직접 확인하세요.

Blender, NVIDIA, Python, Qt, Qwen, Stability AI, Strata, Windows 등은 각 소유자의 상표입니다. kuma-harness는 독립 프로젝트이며 이들과 제휴하거나 보증을 받은 관계가 아닙니다.
