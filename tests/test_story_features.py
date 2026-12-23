from __future__ import annotations

import asyncio
import base64
import io
import json
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import main
from backend.main import app
from backend.models import (
    AISettings, CaptionSettings, CharacterProfile, MediaTimelineItem, MusicSettings, MusicTrack,
    RenderRequest, ScriptLine, TTSEngineSettings, VideoInfo, VoiceSettings,
)
from backend.services import expressive_tts, projects, script as script_mod, tts
from backend.services.ai_scenes import with_character_looks
from backend.services.book_import import read_book
from backend.services.captions import generate_ass_subtitles, write_subtitle_files
from backend.services.local_tts import _float32_to_wav_bytes
from backend.services.media_timeline import resolve_timeline
from backend.services.novel_parser import apply_pronunciations
from backend.services.script import build_script, direct_script, resolve_script
from backend.services.soundscape import plan_music
from backend.services.tts import SegmentTiming, WordTiming, _build_segments, tts_provider

PROSE = '''Sarah slammed the door. "Get out!" she shouted.

John looked away. "I had no choice," he whispered. "They were going to kill you."

"Sarah, please."

"Now."

"I love you," Marcus said, his voice breaking.'''


def _dialogue(text: str) -> list[tuple[str | None, str]]:
    return [(x.speaker, x.emotion) for x in build_script(text) if x.kind == "dialogue"]


# ------------------------------------------------------------------ script


def test_ordinary_prose_gets_speakers_and_emotions():
    assert _dialogue(PROSE) == [
        ("Sarah", "shouting"), ("John", "whispering"), ("John", "whispering"),
        ("John", "neutral"), ("Sarah", "neutral"), ("Marcus", "sad"),
    ]


def test_he_never_means_someone_not_met_yet():
    text = PROSE.replace('"I love you,"', 'Thunder rolled as Marcus arrived.\n\n"I love you,"')
    assert [s for s, _ in _dialogue(text)] == ["Sarah", "John", "John", "John", "Sarah", "Marcus"]
    later = '"Go home," he said.\n\nThe man was Marcus. "Fine," Marcus said.\n\nPeter waved. "Hello," said Peter.'
    assert _dialogue(later)[1][0] == "Marcus" and _dialogue(later)[2][0] == "Peter"


def test_script_never_loses_text():
    joined = " ".join(x.text for x in build_script(PROSE))
    assert joined.split() == PROSE.split()


def test_arabic_dialogue_is_attributed():
    [(speaker, emotion)] = _dialogue("قالت سارة بحزن: «لا أريد الرحيل».")
    assert speaker == "سارة" and emotion in ("sad", "somber")


def test_user_choices_survive_text_edits():
    lines = build_script(PROSE)
    lines[1] = lines[1].model_copy(update={"emotion": "sarcastic", "source": "user"})
    lines[3] = lines[3].model_copy(update={"take": 2})
    kept = resolve_script("A new opening line.\n\n" + PROSE, lines)
    assert next(x for x in kept if x.text == lines[1].text).emotion == "sarcastic"
    assert next(x for x in kept if x.text == lines[3].text).take == 2


def test_ai_direction_respects_user_lines(monkeypatch):
    lines = build_script('"Hello there."\n\n"Goodbye then."')
    lines[1] = lines[1].model_copy(update={"emotion": "happy", "source": "user"})
    monkeypatch.setattr(script_mod, "_parse_direction", lambda raw, key: json.loads(raw, object_hook=lambda d: d) and {
        0: {"speaker": "Mina", "emotion": "tender", "intensity": 0.9}, 1: {"speaker": "Mina", "emotion": "angry"},
    })

    async def brain(*_args, **_kw):
        return '{"ok": 1}'

    monkeypatch.setattr("backend.services.ai_providers.call_text_brain", brain)
    directed = asyncio.run(direct_script(lines, AISettings(), []))
    assert (directed[0].speaker, directed[0].emotion, directed[0].source) == ("Mina", "tender", "ai")
    assert directed[1].emotion == "happy"


def _gemini(monkeypatch, *replies: httpx.Response) -> list[dict]:
    """Answer Gemini text requests with canned replies and record what was asked."""
    from backend.services import ai_providers

    sent, queue = [], list(replies)

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return queue.pop(0)

    real = httpx.AsyncClient
    monkeypatch.setattr(ai_providers.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handle), **kw))
    return sent


GEMINI = AISettings(text_provider="gemini", text_model="gemini-3.5-flash-lite", text_api_key="test")


@pytest.mark.parametrize("reply, kind, wait", [
    (httpx.Response(200, json={"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}), "blocked", None),
    (httpx.Response(200, json={"candidates": [{"finishReason": "SAFETY"}]}), "blocked", None),
    (httpx.Response(429, text='{"retryDelay": "17s"}'), "busy", 18.0),
    (httpx.Response(429, text='{"quotaId": "RequestsPerDay", "retryDelay": "17s"}'), "fatal", None),
    (httpx.Response(503, text="overloaded"), "busy", None),
    (httpx.Response(403, text="bad key"), "fatal", None),
])
def test_ai_direction_says_what_went_wrong(monkeypatch, reply, kind, wait):
    _gemini(monkeypatch, reply)
    with pytest.raises(script_mod.DirectionProblem) as caught:
        asyncio.run(direct_script(build_script(PROSE), GEMINI, []))
    assert (caught.value.kind, caught.value.retry_after) == (kind, wait)
    if "PROHIBITED" in reply.text:
        assert "PROHIBITED_CONTENT" in str(caught.value)


def test_ai_direction_only_touches_the_requested_section(monkeypatch):
    lines = build_script(PROSE)
    reply = json.dumps({"lines": [{"i": i, "emotion": "tender", "intensity": 0.7} for i in range(len(lines))]})
    sent = _gemini(monkeypatch, httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": reply}]}}]}))
    directed = asyncio.run(direct_script(lines, GEMINI, [], [lines[4].id, lines[5].id], with_context=False))
    assert [x.source == "ai" for x in directed] == [i in (4, 5) for i in range(len(lines))]
    assert lines[1].text not in sent[0]["contents"][0]["parts"][0]["text"]


def test_unrevealed_speaker_label_is_not_read_aloud():
    line = build_script("???: [Kyah! Subaru-sama, I am sorry!]")[0]
    assert (line.kind, line.speaker) == ("dialogue", "???")
    assert "?" not in _build_segments("???: [Kyah! Subaru-sama, I am sorry!]", settings=VoiceSettings())[0].tts_text


def test_segments_use_emotion_strength_and_pronunciations():
    settings = VoiceSettings(pronunciations={"Sarah": "Sahra"}, character_voices={"John": "en-US-GuyNeural"})
    segs = _build_segments(PROSE, settings=settings)
    shout = next(s for s in segs if "Get out" in s.text)
    whisper = next(s for s in segs if "no choice" in s.text)
    assert shout.volume > 0 > whisper.volume
    assert whisper.voice_id == "en-US-GuyNeural"
    assert "Sahra" in segs[0].tts_text and "Sarah" in segs[0].text
    flat = _build_segments(PROSE, settings=settings.model_copy(update={"emotion_strength": 0.0}))
    assert {(s.speed, s.pitch, s.volume) for s in flat} == {(settings.speed, settings.pitch, 0)}


def test_pronunciations_match_whole_words_only():
    assert apply_pronunciations("Ren rented Ren's boat", {"ren": "Wren"}) == "Wren rented Wren's boat"


# ------------------------------------------------------- expressive voices


def _speech_wav(seconds: float = 1.2) -> bytes:
    t = np.arange(int(24000 * seconds)) / 24000
    tone = 0.4 * np.sin(2 * np.pi * 180 * t)
    tone[int(0.5 * 24000) : int(0.75 * 24000)] = 0  # one audible pause
    return _float32_to_wav_bytes(tone.astype(np.float32), 24000)


@pytest.fixture
def fake_server(monkeypatch, tmp_path):
    """Answers every HTTP call the expressive voices make; nothing reaches the network."""
    calls: list[tuple[str, dict]] = []
    state = SimpleNamespace(calls=calls, engines=TTSEngineSettings(), handler=None)

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        calls.append((request.url.path, body))
        return state.handler(request, body)

    def client(**kw):
        return httpx.AsyncClient(transport=httpx.MockTransport(handle), **kw)

    monkeypatch.setattr(expressive_tts, "httpx", SimpleNamespace(
        AsyncClient=client, Timeout=httpx.Timeout, Response=httpx.Response))
    monkeypatch.setattr(expressive_tts, "load_engine_settings", lambda: state.engines)
    monkeypatch.setattr(expressive_tts, "expressive_tts_provider", expressive_tts.ExpressiveTTSProvider())
    monkeypatch.setattr(tts, "TTS_CACHE_DIR", tmp_path / "cache")
    return state


def test_gemini_voice_sends_direction_and_recovers_from_rate_limit(fake_server):
    fake_server.engines = TTSEngineSettings(gemini_api_key="test-key")
    audio = base64.b64encode(_speech_wav()).decode()

    def handler(request, body):
        if len(fake_server.calls) == 1:
            return httpx.Response(429, text='{"retryDelay": "0s"}')
        assert request.headers["x-goog-api-key"] == "test-key"
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"inlineData": {"data": audio}}]}}]})

    fake_server.handler = handler
    line = ScriptLine(id="a", text='"Run, now!"', kind="dialogue", emotion="shouting", intensity=0.9)
    data = asyncio.run(tts_provider.synthesize_line(line, VoiceSettings(voice="gemini:Kore"), "gemini:Kore"))
    assert len(data) > 1000
    path, body = fake_server.calls[-1]
    assert path.endswith("gemini-3.8-flash-tts:generateContent")
    part = body["contents"][0]["parts"][0]
    assert part["text"].count("Run, now!") == 1 and part["speech_metadata"]["style"]
    # Same line again comes from the cache; a new take does not
    before = len(fake_server.calls)
    asyncio.run(tts_provider.synthesize_line(line, VoiceSettings(voice="gemini:Kore"), "gemini:Kore"))
    assert len(fake_server.calls) == before
    retake = line.model_copy(update={"take": 1})
    asyncio.run(tts_provider.synthesize_line(retake, VoiceSettings(voice="gemini:Kore"), "gemini:Kore"))
    assert len(fake_server.calls) == before + 1


@pytest.mark.parametrize("flavour", ["tts", "openai"])
def test_chatterbox_both_server_types(fake_server, flavour):
    fake_server.engines = TTSEngineSettings(chatterbox_url="http://127.0.0.1:8004/")

    def handler(request, body):
        if request.url.path == "/get_predefined_voices":
            return httpx.Response(200, json=[{"display_name": "Abby", "filename": "Abby.wav"}]) if flavour == "tts" else httpx.Response(404)
        if request.url.path == "/voices":
            return httpx.Response(200, json={"voices": [{"name": "abby"}]})
        return httpx.Response(200, content=_speech_wav())

    fake_server.handler = handler
    provider = expressive_tts.expressive_tts_provider
    voice = asyncio.run(provider.list_voices())[-1].short_name
    calm = ScriptLine(id="a", text="All was well.")
    wild = calm.model_copy(update={"emotion": "angry", "intensity": 1.0})
    for line in (calm, wild):
        asyncio.run(tts_provider.synthesize_line(line, VoiceSettings(voice=voice), voice))
    spoken = [b for p, b in fake_server.calls if p in ("/tts", "/v1/audio/speech")]
    assert spoken[1]["exaggeration"] > spoken[0]["exaggeration"]


def test_word_timing_follows_real_pauses():
    samples = np.frombuffer(_speech_wav()[44:], dtype="<i2").astype(np.float32) / 32768
    words = expressive_tts.time_words_from_audio("Wait here, please stay.", samples, 24000)
    assert words[1].end == pytest.approx(0.5, abs=0.03)
    assert words[2].start == pytest.approx(0.75, abs=0.03)


# ---------------------------------------------------------- pictures, music


def _items(folder: Path, starts: list[int]) -> list[MediaTimelineItem]:
    items = []
    for i, p in enumerate(starts):
        path = folder / f"{i}.png"
        Image.new("RGB", (64, 36)).save(path)
        items.append(MediaTimelineItem(id=str(i), path=str(path), media_type="image", duration=5, paragraph_start=p))
    return items


@pytest.mark.parametrize("transition", ["cut", "crossfade"])
def test_pictures_change_when_their_paragraph_is_read(tmp_path, transition):
    req = RenderRequest(text="x", output_path="o.mp4", media_items=_items(tmp_path, [0, 2, 5]), media_fit_mode="stretch",
                        media_transition=transition, transition_duration=0.5)
    starts = {0: 2.0, 1: 5.0, 2: 9.4, 3: 12.0, 4: 15.0, 5: 21.7}
    segments = resolve_timeline(req, 30.0, starts).segments
    overlap = 0.5 if transition == "crossfade" else 0.0
    clock, begins = 0.0, []
    for seg in segments:
        begins.append(clock)
        clock += seg.duration - overlap
    assert begins == pytest.approx([0.0, 9.4, 21.7], abs=0.035)


def test_music_follows_mood():
    tracks = [MusicTrack(path="calm", mood="calm"), MusicTrack(path="fight", mood="action")]
    timings = [SegmentTiming(str(i), i, i * 5.0, i * 5.0 + 5, "shouting" if i >= 8 else "neutral") for i in range(16)]
    regions = plan_music(timings, 80.0, MusicSettings(enabled=True, tracks=tracks))
    assert [(r.start, r.track.path) for r in regions] == [(0.0, "calm"), (40.0, "fight")]
    assert regions[-1].end == 80.0


# ---------------------------------------------------------------- captions


def _words() -> list[WordTiming]:
    return [
        WordTiming("Run", 0.0, 0.3, 0, speaker="Mina", emotion="shouting"),
        WordTiming("away!", 0.3, 0.7, 0, speaker="Mina", emotion="shouting"),
        WordTiming("she", 0.8, 1.0, 0), WordTiming("cried.", 1.0, 1.4, 0),
    ]


@pytest.mark.parametrize("animation", ["none", "fade", "pop", "slide_up", "bounce", "reveal"])
def test_caption_styles(animation):
    video = VideoInfo(path="v.mp4", filename="v.mp4", width=1280, height=720, aspect_ratio=1.78, aspect_label="16:9",
                      orientation="landscape", duration=5, fps=30, suggested_words_per_chunk=4, suggested_font_size=80)
    ass = generate_ass_subtitles(_words(), video, CaptionSettings(
        animation=animation, speaker_colors=True, speaker_color_map={"mina": "#112233"}, emotion_styles=True))
    events = [x for x in ass.splitlines() if x.startswith("Dialogue")]
    assert any("&H00332211" in x or "332211" in x for x in events)
    assert not any("she" in x and ("RUN" in x or "Run" in x) for x in events)
    assert ("alpha&HFF" in ass) == (animation == "reveal")


def test_subtitle_files(tmp_path):
    srt, vtt = write_subtitle_files(_words(), CaptionSettings(), tmp_path / "video.mp4")
    assert srt.read_text(encoding="utf-8").startswith("1\n00:00:00,000 --> ")
    assert vtt.read_text(encoding="utf-8").startswith("WEBVTT\n\n00:00:00.000 --> ")


# ------------------------------------------------------- projects & import


def test_project_lifecycle(monkeypatch, tmp_path):
    monkeypatch.setattr(projects, "PROJECTS_DIR", tmp_path / "projects")
    client = TestClient(app)
    made = client.post("/api/projects", json={"name": "Moon Tale", "data": {"chapters": [{"id": "c1"}]}}).json()
    pid = made["id"]
    assert client.put(f"/api/projects/{pid}", json={"cast": {"Mina": "v1"}}).status_code == 200
    assert client.get("/api/projects").json()[0]["chapters"] == 1
    # A damaged save falls back to the previous one
    (tmp_path / "projects" / pid / "project.json").write_text("{broken", encoding="utf-8")
    assert client.get(f"/api/projects/{pid}").json()["name"] == "Moon Tale"
    assert client.get("/api/projects/not-an-id").status_code == 400
    with pytest.raises(ValueError):
        projects.project_dir("../../etc")
    assert client.delete(f"/api/projects/{pid}").status_code == 200
    assert client.get("/api/projects").json() == []
    assert any((tmp_path / "projects" / ".trash").iterdir())


def _epub() -> bytes:
    page = "<html><head><title>x</title></head><body>{}</body></html>"
    body = "<p>" + "The moon rose over the quiet hills. " * 12 + "</p>"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="O/b.opf"/></rootfiles></container>')
        z.writestr("O/b.opf", '<package xmlns:dc="d"><metadata><dc:title>Moon Tale</dc:title></metadata><manifest>'
                   '<item id="a" href="1.xhtml"/><item id="b" href="2.xhtml"/><item id="c" href="3.xhtml"/></manifest>'
                   '<spine><itemref idref="b"/><itemref idref="a"/><itemref idref="c"/></spine></package>')
        z.writestr("O/1.xhtml", page.format(f"<h1>Two</h1>{body}"))
        z.writestr("O/2.xhtml", page.format(f"<h1>One</h1>{body}<hr/><p>Later.</p>"))
        z.writestr("O/3.xhtml", page.format("<p>Carried on.</p>"))
    return out.getvalue()


def test_epub_import_follows_reading_order():
    title, chapters = read_book("b.epub", _epub())
    assert title == "Moon Tale" and [c["title"] for c in chapters] == ["One", "Two"]
    assert "***" in chapters[0]["text"] and chapters[1]["text"].endswith("Carried on.")


def test_text_import_splits_on_chapter_headings():
    text = "Chapter 1: Dawn\n\nIt began.\n\nChapter 2\n\nIt went on.\n\nالفصل الثالث\n\nانتهى."
    _, chapters = read_book("My Book.txt", text.encode("utf-8"))
    assert [c["title"] for c in chapters] == ["Chapter 1: Dawn", "Chapter 2", "الفصل الثالث"]
    with pytest.raises(ValueError):
        read_book("x.pdf", b"")


# ------------------------------------------------------- images, API, queue


def test_character_look_leads_the_prompt_once():
    mina = CharacterProfile(name="Mina", look="silver braids, crimson cloak, amber eyes")
    assert with_character_looks("A girl on a bridge", [mina]).startswith("Mina: silver braids")
    described = "Mina with silver braids, crimson cloak and amber eyes on a bridge"
    assert with_character_looks(described, [mina]) == described


def test_other_websites_cannot_read_settings():
    client = TestClient(app)
    evil = client.get("/api/health", headers={"Origin": "https://evil.example"})
    local = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert "access-control-allow-origin" not in evil.headers
    assert local.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_window_never_shows_an_outdated_page():
    if not main.FRONTEND_DIST.exists():
        pytest.skip("frontend not built")
    client = TestClient(app)
    for path in ("/", "/index.html"):
        assert client.get(path).headers["cache-control"] == "no-cache"


def test_narration_preview_job(monkeypatch, tmp_path):
    async def fake_chapter(**kw):
        audio = tmp_path / "n.mp3"
        audio.write_bytes(b"x")
        return tts.SynthesisResult(audio_path=audio, duration=1.0, words=_words(), title_duration=0.0,
                                   segments=[SegmentTiming("l0", 0, 0.0, 1.4)])

    monkeypatch.setattr(tts_provider, "synthesize_chapter", fake_chapter)
    monkeypatch.setattr("backend.services.narration.NARRATION_DIR", tmp_path / "out")
    with TestClient(app) as client:
        job = client.post("/api/narration/start", json={"text": "Run away!"}).json()
        for _ in range(50):
            status = client.get(f"/api/narration/{job['job_id']}").json()
            if status["state"] != "working":
                break
            time.sleep(0.05)
    assert status["state"] == "done", status["error"]
    assert status["words"][0]["speaker"] == "Mina" and Path(status["audio_path"]).exists()


def test_renders_take_turns(monkeypatch):
    from backend.services.renderer import RenderManager

    manager, running, peak = RenderManager(), 0, 0

    async def fake_run(job, req):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.02)
        running -= 1
        job.status.state = "done"

    monkeypatch.setattr(manager, "_run_job", fake_run)

    async def go():
        ids = [manager.start_job(RenderRequest(text="x", title=f"C{i}", output_path=f"{i}.mp4")).job_id for i in range(3)]
        await asyncio.gather(*(manager.jobs[i].task for i in ids))

    asyncio.run(go())
    assert peak == 1 and [s.title for s in manager.list_statuses()] == ["C0", "C1", "C2"]
