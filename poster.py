#!/usr/bin/env python3
"""
Daily auto-poster for Instagram and X.

Looks for today's folder (date in IST) in:
    X-Posts/YYYY-MM-DD/          -> images (0-4) + caption.txt
    Instagram-Posts/YYYY-MM-DD/  -> images (1-10) + caption.txt

and posts it using the official APIs. Already-posted dates are recorded in
posted.json so a re-run never posts twice.

Usage:
    python poster.py                     # post today's content (IST)
    python poster.py --date 2027-01-05   # post a specific date
    python poster.py --dry-run           # check folders, post nothing
    python poster.py --only x            # only X (or: --only instagram)
"""
import argparse
import datetime as dt
import io
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import List, Optional

import requests

ROOT = Path(__file__).resolve().parent
X_DIR = ROOT / "X-Posts"
IG_DIR = ROOT / "Instagram-Posts"
STATE_FILE = ROOT / "posted.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
CAPTION_FILES = ("caption.txt", "title.txt")

IG_API = "https://graph.instagram.com/v21.0"
X_TWEET_URL = "https://api.x.com/2/tweets"
X_MEDIA_URL_V2 = "https://api.x.com/2/media/upload"


# ---------------------------------------------------------------- helpers
def log(msg: str) -> None:
    print(msg, flush=True)


def env(name: str, required: bool = True) -> Optional[str]:
    value = os.environ.get(name, "").strip()
    if required and not value:
        raise SystemExit(f"Missing environment variable / GitHub secret: {name}")
    return value or None


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"x": {}, "instagram": {}}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def read_post(folder: Path):
    """Return (caption, [image paths]) for a day folder, or None if absent."""
    if not folder.is_dir():
        return None
    caption = ""
    for name in CAPTION_FILES:
        f = folder / name
        if f.exists():
            caption = f.read_text(encoding="utf-8").strip()
            break
    images = sorted(
        p for p in folder.iterdir()
        if p.suffix.lower() in IMAGE_EXTS and not p.name.startswith(".")
    )
    return caption, images


# ---------------------------------------------------------------- X
# X uses OAuth 2.0 (apps made after Dec 2026 cannot use OAuth 1.0a).
# Each refresh returns a NEW refresh token and the old one stops working, so the
# new one is written to X_TOKEN_FILE straight away. The workflow then saves it
# back into the X_REFRESH_TOKEN secret. Run x_login.py once to get the first one.
X_TOKEN_URL = "https://api.x.com/2/oauth2/token"
X_TOKEN_FILE = ROOT / ".x_refresh_token"


def x_refresh_token() -> str:
    if X_TOKEN_FILE.exists() and X_TOKEN_FILE.read_text().strip():
        return X_TOKEN_FILE.read_text().strip()   # latest one from a local run
    return env("X_REFRESH_TOKEN")


def x_access_token() -> str:
    r = requests.post(
        X_TOKEN_URL,
        auth=(env("X_CLIENT_ID"), env("X_CLIENT_SECRET")),
        data={"grant_type": "refresh_token", "refresh_token": x_refresh_token()},
        timeout=60,
    )
    if not r.ok:
        raise RuntimeError(
            f"X token refresh failed ({r.status_code}): {r.text[:300]}. "
            "Run x_login.py again and update the X_REFRESH_TOKEN secret.")
    body = r.json()
    if body.get("refresh_token"):
        X_TOKEN_FILE.write_text(body["refresh_token"])
        X_TOKEN_FILE.chmod(0o600)
    return body["access_token"]


def x_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def x_upload_image(token: str, path: Path) -> str:
    data = path.read_bytes()
    r = requests.post(
        X_MEDIA_URL_V2,
        headers=x_headers(token),
        files={"media": (path.name, data)},
        data={"media_category": "tweet_image"},
        timeout=120,
    )
    if not r.ok:
        raise RuntimeError(f"X media upload failed ({r.status_code}): {r.text[:300]}")
    body = r.json()
    media_id = (body.get("data") or {}).get("id") or body.get("media_id_string")
    if not media_id:
        raise RuntimeError(f"X media upload returned no id: {r.text[:300]}")
    return str(media_id)


def post_to_x(caption: str, images: List[Path]) -> str:
    if len(caption) > 280:
        raise ValueError(f"X caption is {len(caption)} characters (max 280).")
    if len(images) > 4:
        raise ValueError(f"X allows at most 4 images, found {len(images)}.")
    if not caption and not images:
        raise ValueError("X post has neither caption nor images.")
    token = x_access_token()
    media_ids = []
    for img in images:
        log(f"  uploading {img.name} to X")
        media_ids.append(x_upload_image(token, img))
    payload = {"text": caption} if caption else {}
    if media_ids:
        payload["media"] = {"media_ids": media_ids}
    r = requests.post(X_TWEET_URL, headers=x_headers(token), json=payload,
                      timeout=60)
    if not r.ok:
        raise RuntimeError(f"X post failed ({r.status_code}): {r.text}")
    return r.json()["data"]["id"]


# ---------------------------------------------------------------- Instagram
def to_jpeg_bytes(path: Path) -> bytes:
    """Instagram only accepts JPEG; convert anything else."""
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=92)
        return buf.getvalue()


def public_image_url(path: Path) -> str:
    """
    Instagram downloads the image from a public URL. Two ways to provide one:
      IMAGE_HOST=github (default): the repo is public, use raw.githubusercontent.com.
      IMAGE_HOST=s3: upload a JPEG copy to S3 and use a short-lived presigned URL.
    """
    mode = (os.environ.get("IMAGE_HOST") or "github").lower()
    if mode == "s3":
        import boto3
        bucket = env("S3_BUCKET")
        key = f"instagram-tmp/{uuid.uuid4().hex}.jpg"
        s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION"))
        s3.put_object(Bucket=bucket, Key=key, Body=to_jpeg_bytes(path),
                      ContentType="image/jpeg")
        return s3.generate_presigned_url(
            "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=3600)

    if path.suffix.lower() not in (".jpg", ".jpeg"):
        raise ValueError(
            f"{path.name}: Instagram needs JPEG images. Save it as .jpg "
            "(or set IMAGE_HOST=s3 to convert automatically).")
    repo = env("GITHUB_REPOSITORY")          # set automatically in Actions
    ref = env("GITHUB_SHA")                  # set automatically in Actions
    rel = path.relative_to(ROOT).as_posix()
    from urllib.parse import quote
    return f"https://raw.githubusercontent.com/{repo}/{ref}/{quote(rel)}"


def ig_request(method: str, url: str, **params) -> dict:
    params["access_token"] = env("IG_ACCESS_TOKEN")
    r = requests.request(method, url, params=params, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Instagram API error ({r.status_code}): {r.text}")
    return r.json()


def ig_wait_ready(container_id: str) -> None:
    for _ in range(30):
        status = ig_request("GET", f"{IG_API}/{container_id}",
                            fields="status_code").get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram media container {container_id}: {status}")
        time.sleep(5)
    raise RuntimeError(f"Instagram media container {container_id} not ready in time")


def post_to_instagram(caption: str, images: List[Path]) -> str:
    if not images:
        raise ValueError("Instagram post needs at least one image.")
    if len(images) > 10:
        raise ValueError(f"Instagram allows at most 10 images, found {len(images)}.")
    if len(caption) > 2200:
        raise ValueError(f"Instagram caption is {len(caption)} characters (max 2200).")
    user = env("IG_USER_ID")

    if len(images) == 1:
        url = public_image_url(images[0])
        cid = ig_request("POST", f"{IG_API}/{user}/media",
                         image_url=url, caption=caption)["id"]
    else:
        children = []
        for img in images:
            log(f"  preparing {img.name}")
            child = ig_request("POST", f"{IG_API}/{user}/media",
                               image_url=public_image_url(img),
                               is_carousel_item="true")["id"]
            ig_wait_ready(child)
            children.append(child)
        cid = ig_request("POST", f"{IG_API}/{user}/media",
                         media_type="CAROUSEL", children=",".join(children),
                         caption=caption)["id"]
    ig_wait_ready(cid)
    return ig_request("POST", f"{IG_API}/{user}/media_publish",
                      creation_id=cid)["id"]


# ---------------------------------------------------------------- main
def run(date: str, dry_run: bool, only: Optional[str]) -> int:
    state = load_state()
    failures = 0
    platforms = [
        ("x", X_DIR, post_to_x),
        ("instagram", IG_DIR, post_to_instagram),
    ]
    for name, base, poster in platforms:
        if only and only != name:
            continue
        log(f"\n== {name.upper()} - {date}")
        post = read_post(base / date)
        if post is None:
            log(f"  no folder {base.name}/{date} - nothing to post")
            continue
        if date in state.get(name, {}):
            log(f"  already posted (id {state[name][date]}) - skipping")
            continue
        caption, images = post
        log(f"  {len(images)} image(s), caption {len(caption)} chars")
        if dry_run:
            log("  dry run - not posting")
            continue
        try:
            post_id = poster(caption, images)
            state.setdefault(name, {})[date] = post_id
            save_state(state)
            log(f"  posted, id {post_id}")
        except Exception as e:  # keep going so one platform can't block the other
            failures += 1
            log(f"  FAILED: {e}")
    return 1 if failures else 0


def check_all(dry_run_only: bool = True) -> int:
    """Validate every upcoming folder without posting (used by --check)."""
    problems = 0
    for name, base, limit_imgs, limit_cap, need_img in [
        ("x", X_DIR, 4, 280, False), ("instagram", IG_DIR, 10, 2200, True)]:
        if not base.is_dir():
            continue
        for folder in sorted(p for p in base.iterdir() if p.is_dir()):
            try:
                dt.date.fromisoformat(folder.name)
            except ValueError:
                log(f"  {base.name}/{folder.name}: folder name must be YYYY-MM-DD")
                problems += 1
                continue
            caption, images = read_post(folder)
            issues = []
            if len(images) > limit_imgs:
                issues.append(f"{len(images)} images (max {limit_imgs})")
            if len(caption) > limit_cap:
                issues.append(f"caption {len(caption)} chars (max {limit_cap})")
            if need_img and not images:
                issues.append("no image")
            if not caption and not images:
                issues.append("empty")
            status = "; ".join(issues) if issues else "ok"
            problems += bool(issues)
            log(f"  {base.name}/{folder.name}: {len(images)} img, "
                f"{len(caption)} chars - {status}")
    return 1 if problems else 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="YYYY-MM-DD (default: today in IST)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", choices=["x", "instagram"])
    ap.add_argument("--check", action="store_true",
                    help="validate all folders, post nothing")
    args = ap.parse_args()
    if args.check:
        sys.exit(check_all())
    date = args.date or dt.datetime.now(IST).date().isoformat()
    dt.date.fromisoformat(date)  # validate
    sys.exit(run(date, args.dry_run, args.only))


if __name__ == "__main__":
    main()
