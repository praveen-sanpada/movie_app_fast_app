from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pathlib import Path
import os
import mimetypes
from typing import Iterator, Tuple, Optional

app = FastAPI(title="MKV Player via FastAPI")

# Directory that contains your videos
BASE_DIR = Path(__file__).resolve().parent.parent
MEDIA_DIR = (BASE_DIR / "videos").resolve()

# Ensure MKV has a proper mime (some systems may miss it)
mimetypes.add_type("video/x-matroska", ".mkv")

CHUNK_SIZE = 1024 * 1024  # 1MB chunks


def _validate_and_resolve(file: str) -> Path:
    """Resolve a file within MEDIA_DIR and prevent path traversal."""
    candidate = (MEDIA_DIR / file).resolve()
    if not str(candidate).startswith(str(MEDIA_DIR)):
        raise HTTPException(status_code=400, detail="Invalid path.")
    if not candidate.exists() or not candidate.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    return candidate


def _parse_range(range_header: str, file_size: int) -> Tuple[int, int]:
    """
    Parse a Range header like 'bytes=0-1023' or 'bytes=1024-'.
    Returns (start, end) inclusive. Falls back to entire file if malformed.
    """
    try:
        units, _, rng = range_header.partition("=")
        if units.strip() != "bytes":
            raise ValueError
        start_s, _, end_s = rng.partition("-")
        if start_s == "":
            # suffix range '-500' not supported for streaming simplicity
            raise ValueError
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
        if start < 0 or end < start:
            raise ValueError
        end = min(end, file_size - 1)
        return start, end
    except Exception:
        # If malformed, serve the whole file
        return 0, file_size - 1


def _file_iterator(path: Path, start: int, end: int) -> Iterator[bytes]:
    with path.open("rb") as f:
        f.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            chunk = f.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@app.get("/", response_class=HTMLResponse)
async def index():
    """Simple HTML player. Change ?file= if needed."""
    # try to show first mkv found
    files = sorted([p.name for p in MEDIA_DIR.glob("*.mkv")])
    default = files[0] if files else "sample.mkv"
    return f"""
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>MKV Player</title>
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <style>
    * {{
      margin: 0;
      padding: 0;
      box-sizing: border-box;
    }}
    body {{
      font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
      background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
      min-height: 100vh;
      color: #fff;
      overflow-x: hidden;
    }}
    .container {{
      max-width: 1200px;
      margin: 0 auto;
      padding: 2rem;
    }}
    .header {{
      text-align: center;
      margin-bottom: 3rem;
    }}
    .header h1 {{
      font-size: 3rem;
      font-weight: 300;
      margin-bottom: 0.5rem;
      text-shadow: 0 2px 4px rgba(0,0,0,0.3);
    }}
    .player-section {{
      background: rgba(255, 255, 255, 0.1);
      backdrop-filter: blur(10px);
      border-radius: 20px;
      padding: 2rem;
      margin-bottom: 2rem;
      box-shadow: 0 8px 32px rgba(0,0,0,0.3);
    }}
    .controls {{
      display: flex;
      gap: 1rem;
      align-items: center;
      margin-bottom: 2rem;
      flex-wrap: wrap;
    }}
    .file-input {{
      flex: 1;
      min-width: 200px;
      padding: 0.75rem 1rem;
      border: none;
      border-radius: 50px;
      background: rgba(255, 255, 255, 0.2);
      color: #fff;
      font-size: 1rem;
      outline: none;
      transition: all 0.3s ease;
    }}
    .file-input::placeholder {{
      color: rgba(255, 255, 255, 0.7);
    }}
    .file-input:focus {{
      background: rgba(255, 255, 255, 0.3);
      box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.2);
    }}
    .play-btn {{
      padding: 0.75rem 2rem;
      border: none;
      border-radius: 50px;
      background: linear-gradient(45deg, #ff6b6b, #ee5a24);
      color: #fff;
      font-size: 1rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.3s ease;
      box-shadow: 0 4px 15px rgba(255, 107, 107, 0.4);
    }}
    .play-btn:hover {{
      transform: translateY(-2px);
      box-shadow: 0 6px 20px rgba(255, 107, 107, 0.6);
    }}
    .video-container {{
      position: relative;
      border-radius: 15px;
      overflow: hidden;
      box-shadow: 0 10px 40px rgba(0,0,0,0.4);
    }}
    video {{
      width: 100%;
      height: auto;
      display: block;
      background: #000;
    }}
    .file-list-section {{
      background: rgba(255, 255, 255, 0.1);
      backdrop-filter: blur(10px);
      border-radius: 20px;
      padding: 2rem;
      box-shadow: 0 8px 32px rgba(0,0,0,0.3);
    }}
    .file-list-section h3 {{
      font-size: 1.5rem;
      margin-bottom: 1.5rem;
      text-align: center;
    }}
    .file-list {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
      gap: 1rem;
      list-style: none;
    }}
    .file-item {{
      background: rgba(255, 255, 255, 0.1);
      border-radius: 10px;
      padding: 1rem;
      transition: all 0.3s ease;
      cursor: pointer;
      text-align: center;
    }}
    .file-item:hover {{
      background: rgba(255, 255, 255, 0.2);
      transform: translateY(-2px);
    }}
    .file-item a {{
      color: #fff;
      text-decoration: none;
      font-weight: 500;
      display: block;
    }}
    @media (max-width: 768px) {{
      .container {{
        padding: 1rem;
      }}
      .header h1 {{
        font-size: 2rem;
      }}
      .controls {{
        flex-direction: column;
        align-items: stretch;
      }}
      .file-input {{
        min-width: auto;
      }}
      .file-list {{
        grid-template-columns: 1fr;
      }}
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>MKV Player</h1>
    </div>
    <div class="player-section">
      <div class="controls">
        <input id="fname" type="text" class="file-input" value="{default}" placeholder="filename.mkv" />
        <button class="play-btn" onclick="play()">Play</button>
      </div>
      <div class="video-container">
        <video id="vid" controls preload="metadata" src="/video?file={default}"></video>
      </div>
    </div>
    <div class="file-list-section">
      <h3>Available MKV Files</h3>
      <ul id="list" class="file-list"></ul>
    </div>
  </div>
  <script>
    async function loadList() {{
      const rs = await fetch('/list');
      const data = await rs.json();
      const ul = document.getElementById('list');
      ul.innerHTML = '';
      data.files.forEach(name => {{
        const li = document.createElement('li');
        li.className = 'file-item';
        li.innerHTML = `<a href="#" onclick="document.getElementById('fname').value='${{name}}'; play(); return false;">${{name}}</a>`;
        ul.appendChild(li);
      }});
    }}
    function play() {{
      const name = document.getElementById('fname').value.trim();
      const v = document.getElementById('vid');
      v.src = '/video?file=' + encodeURIComponent(name);
      v.play();
    }}
    loadList();
  </script>
</body>
</html>
    """


@app.get("/list")
async def list_files():
    """List MKV files in videos/ directory."""
    files = sorted([p.name for p in MEDIA_DIR.glob("*.mkv")])
    return {"files": files}


@app.get("/video")
async def stream_video(request: Request, file: str):
    """
    Stream the given MKV file with byte-range support.
    Example: /video?file=sample.mkv
    """
    path = _validate_and_resolve(file)
    file_size = path.stat().st_size

    range_header: Optional[str] = request.headers.get("range")
    if range_header:
      start, end = _parse_range(range_header, file_size)
      status_code = 206  # Partial Content
    else:
      start, end = 0, file_size - 1
      status_code = 200

    content_length = end - start + 1
    mime, _ = mimetypes.guess_type(str(path))
    if not mime:
        mime = "video/x-matroska"

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
    }
    if status_code == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"

    return StreamingResponse(
        _file_iterator(path, start, end),
        status_code=status_code,
        media_type=mime,
        headers=headers,
    )
