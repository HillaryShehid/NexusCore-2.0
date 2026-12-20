# NexusRoute free models (tested)

Tested 2026-12-20T07:47:47+00:00 with the prompt `Reply with the word ok.` through NexusRoute. **73 working models** across **6 providers**; 40 failed and disabled; 2 untested and disabled.

Full machine-readable results and exact errors: [`nexusroute-free-models.json`](nexusroute-free-models.json).

## Post-deploy live check

Deployment `114664f3-a528-4b2c-b3f6-632190878a6e` is live on Railway. All 8 sample models answered live through NexusRoute `POST /v1/chat/completions` with matching provider/model headers and no fallback: `gemini-3.1-flash-lite`, `gemini-3.8-flash` (passed on retest after one timeout fallback), `openai/gpt-oss-20b`, `liquid/lfm-3-1.7b:free`, `Qwen3.8-27B`, `DeepSeek-V4.1-Flash-1017`, `kilo-auto/free`, `koboldcpp/Apertus-v1.5-8B`. Live `/v1/models` lists all 67 distinct working model ids (73 models; 6 ids are shared across providers).

## Working models by provider

| Provider | Access | Working | Failed | Untested | Notes |
| --- | --- | ---: | ---: | ---: | --- |
| Google Gemini (`gemini`) | key | 14 | 14 | 0 | Text generateContent models only (TTS/transcribe/image/Lyria/robotics/computer-use excluded). Several pro/omni/preview models returned 429 quota=0 on the free tier (not usable free); 404 IDs are retired for new users. 3 transient 503/timeout models retried in a second pass; 2 recovered. |
| Groq (`groq`) | key | 4 | 0 | 0 | All chat models in /v1/models were tested; whisper/tts/guard models were dropped as non-chat. |
| OpenRouter (`openrouter`) | key | 7 | 7 | 0 | Free :free models only (pricing $0 prompt+completion, chat-capable). First pass stopped after 3 upstream 429/400 glitches; remaining candidates were tested in follow-up, and 1 transient model passed on a second pass. 2 scaledown toolcall-only models need a tools array and fail the plain-prompt test. |
| OVHcloud AI Endpoints (`ovh`) | keyless | 18 | 3 | 0 | All chat models ready on the free keyless tier were tested. solaria-3 and clef-flash returned 404 (retired). Olala-v1.0-translate hit 429 twice (rate limit). |
| Kilo Gateway (`kilo`) | keyless | 8 | 6 | 2 | Only models priced $0 prompt+completion were candidates. Stopped after 3 failures (upstream 429, upstream 400, 401 sign-in required); 2 remaining zero-priced candidates left untested and disabled. |
| AI Horde (`aihorde`) | keyless | 22 | 8 | 0 | First concurrent attempt hit 503 "front holds its maximum of open requests" after 3 glitches and was stopped. Re-run politely one request at a time with a 35s timeout; 22 models answered, 8 failed (4 timeouts, 3 unknown/context/404 errors, 1 model not listed). |
| Pollinations (`pollinations`) | keyless | 0 | 2 | 0 | Broken upstream: both listed alias openai-fast and configured alias openai returned HTTP 400 Invalid model or alias "openai/gpt-6-luna:classic". Provider disabled (not deleted) in the owner pool. |

## Working model IDs by provider

### Google Gemini (14)

- `gemini-3-flash-preview` — quick_chat, coding, research, writing, vision
- `gemini-3.1-flash-lite` — quick_chat, coding, writing, vision
- `gemini-3.1-flash-lite-preview` — quick_chat, coding, writing, vision
- `gemini-3.5-flash` — quick_chat, coding, research, writing, vision
- `gemini-3.5-flash-lite` — quick_chat, coding, writing, vision
- `gemini-3.6-flash` — quick_chat, coding, research, writing, vision
- `gemini-3.7-flash` — quick_chat, coding, research, writing, vision
- `gemini-3.8-flash` — quick_chat, coding, research, writing, vision
- `gemini-4-helium` — quick_chat, coding, research, writing, vision
- `gemini-flash-latest` — quick_chat, coding, research, writing, vision
- `gemini-flash-lite-latest` — quick_chat, coding, writing, vision
- `gemini-helium` — quick_chat, coding, research, writing, vision
- `gemma-4-26b-a4b-it` — coding, research, writing, vision
- `gemma-4-31b-it` — coding, research, writing, vision

### Groq (4)

- `allam-2-7b` — quick_chat, coding, writing
- `openai/gpt-oss-120b` — coding, research, writing
- `openai/gpt-oss-20b` — coding, writing
- `qwen/qwen3.8-27b` — coding, research, writing

### OpenRouter (7)

- `liquid/lfm-3-1.7b:free` — quick_chat, writing
- `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` — coding, research, writing, vision
- `nvidia/nemotron-3.5-lightning:free` — quick_chat, coding, research, writing
- `nvidia/nemotron-3.5-super-vl:free` — coding, writing, vision
- `prime-intellect/intellect-4:free` — coding, research, writing
- `recursive/flint-v1.1:free` — quick_chat, coding, research, writing
- `~recursive/flint-latest:free` — quick_chat, coding, research, writing

### OVHcloud AI Endpoints (18)

- `DeepSeek-V4.1-Flash-1017` — quick_chat, coding, research, writing
- `Meta-Llama-3_3-70B-Instruct` — coding, research, writing
- `Mistral-Small-3.2-24B-Instruct-2506` — coding, research, writing
- `Olala-v1.0-mini-7A1B` — quick_chat, writing
- `Olala-v1.0-summarise` — quick_chat, writing
- `Qwen2.5-VL-72B-Instruct` — coding, research, writing, vision
- `Qwen3.5-397B-A17B` — coding, research, writing
- `Qwen3.5-9B` — quick_chat, coding, research, writing
- `Qwen3.6-27B` — coding, research, writing
- `Qwen3.8-27B` — coding, research, writing
- `gemma-4-26b-a4b` — coding, research, writing
- `gpt-oss-120b` — coding, research, writing
- `gpt-oss-20b` — coding, writing
- `laguna-xs-2.1` — coding, writing
- `nemotron3-nano-30b` — coding, research, writing
- `nemotron3-omni-30b` — coding, research, writing, vision
- `qwen3-vl-30b-a3b` — coding, research, writing, vision
- `qwen3.6-35b-a3b` — coding, research, writing

### Kilo Gateway (8)

- `kilo-auto/free` — quick_chat, coding, research, writing
- `liquid/lfm-3-1.7b:free` — quick_chat, writing
- `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` — coding, research, writing, vision
- `nvidia/nemotron-3.5-lightning:free` — quick_chat, coding, research, writing
- `nvidia/nemotron-3.5-super-vl:free` — coding, writing, vision
- `recursive/flint-v1.1:free` — quick_chat, coding, research, writing
- `upstage/solar-mini-4-5-free` — quick_chat, coding, research, writing
- `~recursive/flint-latest:free` — quick_chat, coding, research, writing

### AI Horde (22)

- `koboldcpp/Apertus-v1.5-8B` — quick_chat, writing
- `koboldcpp/Gemma-4-E4B-it-Ultra-Uncensored-Heretic` — quick_chat, writing
- `koboldcpp/L3-8B-Lunaris-v1.i1-Q4_K_M` — quick_chat, coding, writing
- `koboldcpp/L3-8B-Stheno-v3.2` — quick_chat, writing
- `koboldcpp/L3-Super-Nova-RP-8B` — quick_chat, writing
- `koboldcpp/LFM3-1.7B-Q8_0.gguf` — quick_chat, writing
- `koboldcpp/Llama-3-Lumimaid-8B-v0.1` — quick_chat, writing
- `koboldcpp/Llama-3.2-1B-Instruct` — quick_chat, writing
- `koboldcpp/Llama-3.2-3B-Instruct` — quick_chat, coding, writing
- `koboldcpp/Mistral-Small-24B-Instruct-2501-IQ4_XS` — coding, research, writing
- `koboldcpp/Qwen2.5-0.5B-Instruct` — quick_chat, writing
- `koboldcpp/Qwen2.5-1.5B-Instruct` — quick_chat, writing
- `koboldcpp/Qwen3-1.7B` — quick_chat, writing
- `koboldcpp/Qwen3-Coder-Next` — coding, research, writing
- `koboldcpp/RPBizkit-Gemma4-v2-26B-A4B` — coding, research, writing
- `koboldcpp/debug-Gemma-4-E2B-it-ARA-Abliterated.i1` — quick_chat, coding, writing
- `koboldcpp/debug-Vesper-26B-A4B-Nocturne.i1-Q4_K_M_hb16` — quick_chat, writing
- `koboldcpp/gemma-4-12B-it` — quick_chat, coding, writing
- `koboldcpp/gemma-4-E4B-it` — quick_chat, coding, writing
- `koboldcpp/hamzah0asadullah/Schauspieler-1B` — quick_chat, writing
- `koboldcpp/koboldcpp` — writing
- `koboldcpp/mini-magnum-12b-v1.1` — quick_chat, writing

## Moved on from / stopped

- **OpenRouter**: Free :free models only (pricing $0 prompt+completion, chat-capable). First pass stopped after 3 upstream 429/400 glitches; remaining candidates were tested in follow-up, and 1 transient model passed on a second pass. 2 scaledown toolcall-only models need a tools array and fail the plain-prompt test.
- **Kilo Gateway**: Only models priced $0 prompt+completion were candidates. Stopped after 3 failures (upstream 429, upstream 400, 401 sign-in required); 2 remaining zero-priced candidates left untested and disabled.
- **AI Horde**: First concurrent attempt hit 503 "front holds its maximum of open requests" after 3 glitches and was stopped. Re-run politely one request at a time with a 35s timeout; 22 models answered, 8 failed (4 timeouts, 3 unknown/context/404 errors, 1 model not listed).
- **Pollinations**: Broken upstream: both listed alias openai-fast and configured alias openai returned HTTP 400 Invalid model or alias "openai/gpt-6-luna:classic". Provider disabled (not deleted) in the owner pool.

## Disabled and listed (not deleted)

- `gemini` / `antigravity-preview-05-2026` — failed (400: This model only supports Interactions API.)
- `gemini` / `gemini-2.5-flash` — failed (404: This model models/gemini-2.5-flash is no longer available to new users. Please update your code to use models/gemini-3.5-flash-lite for the )
- `gemini` / `gemini-2.5-flash-lite` — failed (404: This model models/gemini-2.5-flash-lite is no longer available to new users. Please update your code to use models/gemini-3.5-flash-lite for)
- `gemini` / `gemini-2.5-pro` — failed (404: This model models/gemini-2.5-pro is no longer available to new users. Please update your code to use models/gemini-3.8-flash for the latest )
- `gemini` / `gemini-3.1-pro-preview` — failed (429: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.g)
- `gemini` / `gemini-3.1-pro-preview-customtools` — failed (429: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.g)
- `gemini` / `gemini-4-argon` — failed (404: This model models/gemini-4-argon is no longer available to new users. Please update your code to use models/gemini-4-carbon for the latest f)
- `gemini` / `gemini-4-carbon` — failed (429: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.g)
- `gemini` / `gemini-4-hydrogen` — failed (0: The provider did not answer in time.)
- `gemini` / `gemini-4-neon` — failed (429: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.g)
- `gemini` / `gemini-omni-1.1-flash` — failed (429: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.g)
- `gemini` / `gemini-omni-1.2-flash` — failed (429: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.g)
- `gemini` / `gemini-omni-flash-preview` — failed (429: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.g)
- `gemini` / `gemini-pro-latest` — failed (429: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.g)
- `openrouter` / `google/gemma-4-26b-a4b-it:free` — failed (429: Provider returned error)
- `openrouter` / `google/gemma-4-31b-it:free` — failed (429: Provider returned error)
- `openrouter` / `nvidia/nemotron-3-ultra-550b-a55b:free` — failed (400: Provider returned error)
- `openrouter` / `scaledown/toolcall-fast:free` — failed (400: The toolcall model requires a non-empty 'tools' array; it can only respond with a tool choice)
- `openrouter` / `scaledown/toolcall:free` — failed (400: The toolcall model requires a non-empty 'tools' array; it can only respond with a tool choice)
- `openrouter` / `z-ai/glm-5.3:free` — failed (429: Provider returned error)
- `openrouter` / `~z-ai/glm-latest:free` — failed (429: Provider returned error)
- `ovh` / `Olala-v1.0-translate` — failed (429: The provider returned 429.)
- `ovh` / `clef-flash` — failed (404: The model `clef-flash` does not exist.)
- `ovh` / `solaria-3` — failed (404: The model `solaria-3` does not exist.)
- `kilo` / `nvidia/nemotron-3-ultra-550b-a55b:free` — failed (400: Provider returned error)
- `kilo` / `prime-intellect/intellect-4:free` — failed (429: Provider returned error)
- `kilo` / `recursive/flint-v1.1` — failed (401: You need to sign in to use this model.)
- `kilo` / `scaledown/toolcall-fast:free` — failed (400: The toolcall model requires a non-empty 'tools' array; it can only respond with a tool choice)
- `kilo` / `scaledown/toolcall:free` — failed (400: The toolcall model requires a non-empty 'tools' array; it can only respond with a tool choice)
- `kilo` / `subquadratic/subq-savant-1.4` — failed (401: You need to sign in to use this model.)
- `aihorde` / `Nanbeige/Nanbeige4.3-3B` — failed (404: The model 'Nanbeige/Nanbeige4.3-3B' is not known to this horde: the text model reference does not list it and no online worker serves chat j)
- `aihorde` / `Qwen/Qwen3.8-Flash-Next` — failed (0: ReadTimeout: timeout/unreachable)
- `aihorde` / `Qwen/Qwen4-35B-A3B` — failed (0: ReadTimeout: timeout/unreachable)
- `aihorde` / `koboldcpp/Inkling-2-Mini` — failed (400: No worker eligible for this request currently declares a context length that high; the largest any online worker for the model declares now )
- `aihorde` / `koboldcpp/L3-8B-Stheno-v3.4-Q4_K_M` — failed (0: ReadTimeout: timeout/unreachable)
- `aihorde` / `koboldcpp/Qwen 3.5-4B` — failed (0: ReadTimeout: timeout/unreachable)
- `aihorde` / `koboldcpp/Qwen3-0.6B` — failed (0: ReadTimeout: timeout/unreachable)
- `aihorde` / `koboldcpp/Qwen_Qwen3-0.6B-IQ4_XS` — failed (0: ReadTimeout: timeout/unreachable)
- `pollinations` / `openai` — failed (400: Invalid model or alias: "openai/gpt-6-luna:classic". Must be a valid model name or alias.)
- `pollinations` / `openai-fast` — failed (400: Invalid model or alias: "openai/gpt-6-luna:classic". Must be a valid model name or alias.)
- `kilo` / `scaledown/toolcall` — untested (Not reached before the Kilo provider stop rule.)
- `kilo` / `stealth/glyph-cluster` — untested (Not reached before the Kilo provider stop rule.)

- `openai-compatible-chat-3f923316-569c-4f12-96bc-a9037f143aa5` (nexusroute combo 1) — Points at retired https://nexus-route.onrender.com/v1; old combo node. Disabled (status invalid) in the owner pool, not deleted.
- `custom_125f6afc8c8e` (nexusroute combo 1 (custom)) — Points at retired https://nexus-route.onrender.com/v1; already status invalid. Left disabled, not deleted.
- `custom_cafd8c2dbbd3` (OpenRouter free (custom)) — Active duplicate of the OpenRouter provider: same base URL and identical key as the owner OpenRouter key; counted once under openrouter.
- `cloudflare-playground` (provider) — Excluded browser/web-cookie provider (hosted-only rule: needs a local browser session, not a hosted text API). Disabled in the owner keyless list, not counted.
- `duckduckgo-web` (provider) — Excluded browser/web-cookie provider (hosted-only rule). Disabled in the owner keyless list, not counted.
- `veoaifree-web` (provider) — Excluded browser/web-cookie video provider (hosted-only rule). Disabled in the owner keyless list, not counted.
- `bilibili-index-translate` (provider) — Excluded web translation provider (hosted-only rule). Disabled in the owner keyless list, not counted.
- Kilo untested: `scaledown/toolcall`, `stealth/glyph-cluster` — Stopped testing Kilo after 3 failures; these 2 zero-priced candidates were not reached. Listed as untested and NOT enabled.

## Needs the owner

These free-tier providers are in the NexusRoute provider catalog but have no owner key saved. Add a key to raise the model count:

| Provider | Why | Signup page |
| --- | --- | --- |
| Cerebras (`cerebras`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner (One-time $5 starting credit; sign in and open API Keys in the console.). | https://cloud.cerebras.ai/ |
| Cohere (`cohere`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner (Free trial key: 1,000 API calls per month for testing; 20 requests per minute on Chat.). | https://dashboard.cohere.com/api-keys |
| NVIDIA NIM (`nvidia`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner (Free developer access with about 40 requests per minute.). | https://build.nvidia.com/settings/api-keys |
| SambaNova (`sambanova`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner ($5 free credits on signup for 30 days; no card required.). | https://cloud.sambanova.ai/apis |
| SiliconFlow (`siliconflow`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner ($1 free credits plus some currently $0 models after verification; strong models use credits.). | https://cloud.siliconflow.com/account/ak |
| DeepInfra (`deepinfra`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner (Free signup credits for API testing and model exploration.). | https://deepinfra.com/dash/keys |
| Z.ai (GLM) (`zai`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner (GLM Flash models are free; no card required. Rate limits are not published.). | https://z.ai/manage-apikey/apikey-list |
| Cloudflare Workers AI (`cloudflare`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner (10,000 Neurons per day free. Replace {account_id} in the base URL with your Cloudflare account ID.). | https://dash.cloudflare.com/profile/api-tokens |
| FreeLLMAPI (`freellmapi`) | Free-tier provider in the NexusRoute catalog but no key is saved for the owner (Self-hosted router: one key exposes all models from your instance. freellmapi.co is the project site; edit the base URL to your instance (for example a public tunnel to the desktop app on port 31415).). | https://freellmapi.co/ |

Note: the owner Gemini key was valid all along; its pool entry only carried a stale error for the retired `gemini-2.5-flash`. The stale error was cleared and all Gemini free text models were tested.

