# Nexus model check

Real check run: `2026-12-22T09:57:31+00:00`.
One tiny request (`say ok`) per model, one model at a time, with a 4.0 second timeout.
A model is counted as answered only after a real non-empty reply.
A listed model is never counted as working.

## Totals

- **0 keys answered** (0 saved keys in the pool)
- **23 models answered** of 74 listed models
- **26 failed**
- **25 not tested**
- **3 keyless routes answered** of 4 enabled

Keys answered counts saved provider keys only. Keyless routes have no key and are shown separately.

## Per-provider results

| Provider | Key label | Kind | Models on that key | Answered | Failed | Not tested |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Pollinations (`pollinations`) | Pollinations (keyless) | keyless | 1 | 0 | 1 | 0 |
| AI Horde (`aihorde`) | AI Horde (keyless) | keyless | 22 | 1 | 21 | 0 |
| Kilo Gateway (`kilo`) | Kilo Gateway (keyless) | keyless | 8 | 5 | 3 | 0 |
| OVHcloud AI Endpoints (`ovh`) | OVHcloud AI Endpoints (keyless) | keyless | 18 | 17 | 1 | 0 |
| Google Gemini (`gemini`) | No key saved | missing_key | 14 | 0 | 0 | 14 |
| Groq (`groq`) | No key saved | missing_key | 4 | 0 | 0 | 4 |
| OpenRouter (`openrouter`) | No key saved | missing_key | 7 | 0 | 0 | 7 |

## Providers with no answers or not tested

| Provider | Models | Reason |
| --- | ---: | --- |
| Pollinations (`pollinations`) | 1 | The provider rejected the request (HTTP 400). |
| Google Gemini (`gemini`) | 14 | No key saved in this pool. |
| Groq (`groq`) | 4 | No key saved in this pool. |
| OpenRouter (`openrouter`) | 7 | No key saved in this pool. |

## Model results

| Provider | Key label | Model | Status | Reason | Time |
| --- | --- | --- | --- | --- | ---: |
| Pollinations | Pollinations (keyless) | `openai` | failed | The provider rejected the request (HTTP 400). | 337 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Apertus-v1.5-8B` | failed | The provider did not answer in time. | 4608 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Qwen3-1.7B` | failed | The provider had a server error (HTTP 503). | 979 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Gemma-4-E4B-it-Ultra-Uncensored-Heretic` | failed | The provider did not answer in time. | 4815 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/L3-8B-Lunaris-v1.i1-Q4_K_M` | failed | The provider did not answer in time. | 4563 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/L3-8B-Stheno-v3.2` | failed | The provider did not answer in time. | 4505 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/L3-Super-Nova-RP-8B` | failed | The provider had a server error (HTTP 503). | 1015 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/LFM3-1.7B-Q8_0.gguf` | failed | The model was not found at this provider (HTTP 404). | 3669 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Llama-3-Lumimaid-8B-v0.1` | failed | The provider did not answer in time. | 4688 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Llama-3.2-1B-Instruct` | failed | The provider had a server error (HTTP 503). | 1285 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Llama-3.2-3B-Instruct` | failed | The provider did not answer in time. | 4632 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Mistral-Small-24B-Instruct-2501-IQ4_XS` | failed | The provider had a server error (HTTP 503). | 1130 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Qwen2.5-0.5B-Instruct` | failed | The provider did not answer in time. | 4422 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Qwen2.5-1.5B-Instruct` | failed | The provider did not answer in time. | 4882 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/Qwen3-Coder-Next` | failed | The provider had a server error (HTTP 503). | 713 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/RPBizkit-Gemma4-v2-26B-A4B` | failed | The provider did not answer in time. | 4380 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/debug-Gemma-4-E2B-it-ARA-Abliterated.i1` | failed | The provider did not answer in time. | 4397 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/debug-Vesper-26B-A4B-Nocturne.i1-Q4_K_M_hb16` | failed | The provider did not answer in time. | 4395 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/gemma-4-12B-it` | failed | The provider had a server error (HTTP 503). | 1659 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/gemma-4-E4B-it` | answered |  | 2911 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/hamzah0asadullah/Schauspieler-1B` | failed | The model was not found at this provider (HTTP 404). | 1225 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/koboldcpp` | failed | The model was not found at this provider (HTTP 404). | 1072 ms |
| AI Horde | AI Horde (keyless) | `koboldcpp/mini-magnum-12b-v1.1` | failed | The provider did not answer in time. | 4529 ms |
| Kilo Gateway | Kilo Gateway (keyless) | `kilo-auto/free` | answered |  | 583 ms |
| Kilo Gateway | Kilo Gateway (keyless) | `nvidia/nemotron-3.5-lightning:free` | failed | The provider did not answer in time. | 4124 ms |
| Kilo Gateway | Kilo Gateway (keyless) | `recursive/flint-v1.1:free` | failed | The provider did not answer in time. | 4056 ms |
| Kilo Gateway | Kilo Gateway (keyless) | `nvidia/nemotron-3.5-super-vl:free` | answered |  | 1356 ms |
| Kilo Gateway | Kilo Gateway (keyless) | `liquid/lfm-3-1.7b:free` | answered |  | 1004 ms |
| Kilo Gateway | Kilo Gateway (keyless) | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | answered |  | 1392 ms |
| Kilo Gateway | Kilo Gateway (keyless) | `upstage/solar-mini-4-5-free` | answered |  | 601 ms |
| Kilo Gateway | Kilo Gateway (keyless) | `~recursive/flint-latest:free` | failed | The provider did not answer in time. | 4050 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Qwen3.5-397B-A17B` | answered |  | 3155 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Qwen3.8-27B` | answered |  | 1001 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Qwen3.6-27B` | answered |  | 1686 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `DeepSeek-V4.1-Flash-1017` | answered |  | 1984 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `gpt-oss-120b` | answered |  | 1772 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `gemma-4-26b-a4b` | failed | Rate limited or quota reached (HTTP 429). | 516 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `laguna-xs-2.1` | answered |  | 2189 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Meta-Llama-3_3-70B-Instruct` | answered |  | 773 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Mistral-Small-3.2-24B-Instruct-2506` | answered |  | 602 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Olala-v1.0-mini-7A1B` | answered |  | 1045 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Olala-v1.0-summarise` | answered |  | 1156 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Qwen2.5-VL-72B-Instruct` | answered |  | 602 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `Qwen3.5-9B` | answered |  | 1533 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `gpt-oss-20b` | answered |  | 744 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `nemotron3-nano-30b` | answered |  | 2188 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `nemotron3-omni-30b` | answered |  | 751 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `qwen3-vl-30b-a3b` | answered |  | 694 ms |
| OVHcloud AI Endpoints | OVHcloud AI Endpoints (keyless) | `qwen3.6-35b-a3b` | answered |  | 1446 ms |
| Google Gemini | No key saved | `gemini-3.8-flash` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-3.6-flash` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-3.5-flash-lite` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-3.1-flash-lite` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-3-flash-preview` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-3.1-flash-lite-preview` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-3.5-flash` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-3.7-flash` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-4-helium` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-flash-latest` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-flash-lite-latest` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemini-helium` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemma-4-26b-a4b-it` | not_tested | No key saved in this pool. | 0 ms |
| Google Gemini | No key saved | `gemma-4-31b-it` | not_tested | No key saved in this pool. | 0 ms |
| Groq | No key saved | `openai/gpt-oss-120b` | not_tested | No key saved in this pool. | 0 ms |
| Groq | No key saved | `openai/gpt-oss-20b` | not_tested | No key saved in this pool. | 0 ms |
| Groq | No key saved | `qwen/qwen3.8-27b` | not_tested | No key saved in this pool. | 0 ms |
| Groq | No key saved | `allam-2-7b` | not_tested | No key saved in this pool. | 0 ms |
| OpenRouter | No key saved | `nvidia/nemotron-3.5-lightning:free` | not_tested | No key saved in this pool. | 0 ms |
| OpenRouter | No key saved | `nvidia/nemotron-3.5-super-vl:free` | not_tested | No key saved in this pool. | 0 ms |
| OpenRouter | No key saved | `recursive/flint-v1.1:free` | not_tested | No key saved in this pool. | 0 ms |
| OpenRouter | No key saved | `liquid/lfm-3-1.7b:free` | not_tested | No key saved in this pool. | 0 ms |
| OpenRouter | No key saved | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | not_tested | No key saved in this pool. | 0 ms |
| OpenRouter | No key saved | `prime-intellect/intellect-4:free` | not_tested | No key saved in this pool. | 0 ms |
| OpenRouter | No key saved | `~recursive/flint-latest:free` | not_tested | No key saved in this pool. | 0 ms |
