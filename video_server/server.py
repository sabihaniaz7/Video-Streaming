"""
Video backend: upload -> process with FFmpeg -> serve HLS and DASH.
"""
import shutil
import subprocess
import uuid
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles

MEDIA = Path('media')
MEDIA.mkdir(exist_ok = True)

app = FastAPI()
jobs: dict[str, str]={} # video_id -> processing | ready | failed (use a database in production)

# The "bitrate ladder": the same video at several qualities.
# (name, height, video bitrate in kbps)
# Bitrate means how much data is used per second of video.
LADDER = [("360p", 360, 800), ("480p", 480, 1400), ("720p", 720, 2800)]
AUDIO_KBPS = 128
SEGMENT = 4 #seconds per chunk

def run(cmd: list[str], cwd: Path | None = None) -> str:
    # A list (not a shell string) prevents command injection.
    return subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=cwd).stdout

def has_audio(src: Path) -> bool:
    out = run(["ffprobe", "-v", "error", "-select_streams", "a",
               "-show_entries", "stream=index", "-of", "csv=p=0", str(src)])
# strip() removes whitespace from the beginning and end of a string
    return bool(out.strip())

# Keyframe exactly every SEGMENT seconds, in every quality.
# Without this the player cannot switch quality cleanly between chunks.
KEYFRAMES = ["-force_key_frames", f"expr:gte(t,n_forced*{SEGMENT})", "-sc_threshold", "0"]

def make_hls(src: Path, out:Path):
    """HLS = .m3u8 text playlists + small video segments (.ts)."""
    # It's the required header of an M3U8 playlist.
    master=  ["#EXTM3U"]
    for name, height, kbps in LADDER:
        (out/name).mkdir(parents=True)
        run(["ffmpeg", "-y", "-i", str(src),
             "-map", "0:v:0", "-map", "0:a:0?",        # "?" means audio is optional
             "-vf", f"scale=-2:{height}",              # -2 keeps aspect ratio, even width
             "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",  # H.264
             "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k",
             *KEYFRAMES,
             "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k",
             "-hls_time", str(SEGMENT),
             "-hls_playlist_type", "vod",              # finished video, not live
             "-hls_segment_filename", str(out / name / "seg_%03d.ts"),
             str(out / name / "index.m3u8")])
            # The master playlist lists every quality. BANDWIDTH is in bits per second.
        """kbps + AUDIO_KBPS combines video and audio bitrates.
- * 1000 converts kilobits into bits.
- * 1.1 adds a 10% safety margin.
- int() converts the result into an integer."""
        bandwidth = int((kbps + AUDIO_KBPS) * 1000 * 1.1)
        master += [f"#EXT-X-STREAM-INF:BANDWIDTH={bandwidth}", f"{name}/index.m3u8"]
    (out / "master.m3u8").write_text("\n".join(master) + "\n")
# ==============================================================
def make_dash(src: Path, out: Path):
    """DASH = one .mpd (XML) manifest + .m4s segments."""
    out.mkdir(parents=True)
    src = src.resolve()
    out = out.resolve()
    n = len(LADDER)
    # Split the input video into n copies and scale each one.
    graph = f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n))
    for i, (_, height, _) in enumerate(LADDER):
        graph += f";[s{i}]scale=-2:{height}[v{i}]"

    cmd = ["ffmpeg", "-y", "-i", str(src), "-filter_complex", graph]
    for i, (_, _, kbps) in enumerate(LADDER):
        cmd += ["-map", f"[v{i}]", f"-b:v:{i}", f"{kbps}k",
                f"-maxrate:v:{i}", f"{kbps}k", f"-bufsize:v:{i}", f"{kbps * 2}k"]
    sets = "id=0,streams=v"
    if has_audio(src):
        cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k"]
        sets += " id=1,streams=a"
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", *KEYFRAMES,
            "-f", "dash", "-seg_duration", str(SEGMENT),
            "-use_template", "1", "-use_timeline", "1",
            "-adaptation_sets", sets,
            "-init_seg_name", "init-stream$RepresentationID$.m4s",
            "-media_seg_name", "chunk-stream$RepresentationID$-$Number%05d$.m4s",
            "manifest.mpd"]
    run(cmd, cwd=out)

def process(video_id: str, src: Path):
    try:
        out = MEDIA / video_id
        make_hls(src, out/"hls")
        make_dash(src, out/'dash')
        # Thumbnail: grab the first frame.
        run(["ffmpeg", "-y", "-i", str(src), "-frames:v", "1", str(out / "thumb.jpg")])
        jobs[video_id] = 'ready'
    except subprocess.CalledProcessError as e:
        print(e.stderr) # FFmpeg writes its errors here
        jobs[video_id] = 'failed'
    except FileNotFoundError as e:
        print(f"Required executable not found: {e.filename}")
        jobs[video_id] = 'failed'


@app.post('/videos')
def upload(file: UploadFile, tasks: BackgroundTasks):
     # Files that are not videos make FFmpeg fail, so their status becomes "failed".
    video_id = uuid.uuid4().hex  # never trust the client's file name
    folder = MEDIA / video_id
    folder.mkdir()
    src = folder / 'source'
    with src.open('wb') as f:
        shutil.copyfileobj(file.file, f)# copies in chunks, not all into RAM
    jobs[video_id] = 'processing'
    tasks.add_task(process, video_id,src) # encode after responding
    return {"id": video_id}

@app.get("/videos/{video_id}")
def status(video_id: str):
    if video_id not in jobs:
        raise HTTPException(status_code=404, detail="Unknown video")
    return {"status": jobs[video_id]}

# Streaming is just serving static files over HTTP.
app.mount("/media", StaticFiles(directory=MEDIA), name="media")