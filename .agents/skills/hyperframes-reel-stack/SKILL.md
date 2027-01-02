---
name: hyperframes-reel-stack
description: Reference for HyperFrames (Apache-2.0 open-source AI video editor) plus the free tools around it (FFmpeg, Whisper, yt-dlp). Use for the reel editor's render stack.
license: Apache-2.0
---
# HyperFrames reel editor stack

- Repo: https://github.com/heygen-com/hyperframes (Apache-2.0). This is the engine behind Hilal's "Set up Claude Code as your video editing studio" and "Claude transcribed video and cut every silence" reels.
- Helper tools: FFmpeg, openai/whisper or ggml-org/whisper.cpp (transcribe), yt-dlp/yt-dlp (download).
- Size: HyperFrames is about 615 MB. It is **not** vendored. Fetch it on demand:

```bash
bash .agents/skills/hyperframes-reel-stack/fetch.sh
```

(script clones a shallow copy into ~/.cache/nexus-skills/hyperframes and prints the path)
- When to use: for end-to-end video editing, silence cutting, captions and motion graphics via Claude Code. Check `backend/app/services/reel_tools.py` first: NexusCore's own reel editor already checks for FFmpeg, edge-tts and faster-whisper.
