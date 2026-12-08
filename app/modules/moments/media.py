"""
Cloudinary helpers for Moments: signed direct-upload parameters, upload-response verification and delivery URLs.

Only stdlib is used here so the signing and URL rules are unit-tested without the SDK or network. The server chooses the
public_id (`<folder>/<user_id>/<random>`), so a user can only register assets that sit under their own prefix.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import time
import uuid
from typing import Optional

IMAGE_FORMATS = "jpg,jpeg,png,webp,heic,heif,gif"
VIDEO_FORMATS = "mp4,mov,webm,m4v,3gp"
AUDIO_FORMATS = "m4a,mp3,webm,ogg,wav,aac,mp4"
_KIND_RESOURCE = {"image": "image", "video": "video", "audio": "video"}      # Cloudinary stores audio under "video"
_KIND_FORMATS = {"image": IMAGE_FORMATS, "video": VIDEO_FORMATS, "audio": AUDIO_FORMATS}


def resource_type_for(kind: str) -> str:
    return _KIND_RESOURCE[kind]


def new_public_id(folder: str, user_id: uuid.UUID, kind: str) -> str:
    return f"{folder.strip('/')}/{user_id}/{kind}_{uuid.uuid4().hex}"


def owns_public_id(public_id: str, folder: str, user_id: uuid.UUID) -> bool:
    return public_id.startswith(f"{folder.strip('/')}/{user_id}/") and ".." not in public_id and bool(re.fullmatch(r"[A-Za-z0-9_\-/]+", public_id))


def _sign(params: dict, api_secret: str) -> str:
    to_sign = "&".join(f"{k}={params[k]}" for k in sorted(params) if params[k] not in (None, ""))
    return hashlib.sha1((to_sign + api_secret).encode()).hexdigest()


def sign_upload(*, kind: str, user_id: uuid.UUID, folder: str, cloud_name: str, api_key: str, api_secret: str, now: Optional[int] = None) -> dict:
    """What the client needs to POST a file straight to Cloudinary. The signature covers public_id, allowed_formats and
    timestamp, so the client cannot pick another location or format; it is only valid for about an hour."""
    public_id = new_public_id(folder, user_id, kind)
    params = {"public_id": public_id, "allowed_formats": _KIND_FORMATS[kind], "timestamp": int(now if now is not None else time.time())}
    return {
        "upload_url": f"https://api.cloudinary.com/v1_1/{cloud_name}/{resource_type_for(kind)}/upload",
        "api_key": api_key, "cloud_name": cloud_name, "resource_type": resource_type_for(kind),
        "public_id": public_id, "allowed_formats": params["allowed_formats"], "timestamp": params["timestamp"],
        "signature": _sign(params, api_secret),
    }


def verify_upload_response(*, public_id: str, version: int, signature: str, api_secret: str) -> bool:
    """Cloudinary signs its upload response with the account secret: sha1("public_id=..&version=.." + secret)."""
    expected = hashlib.sha1(f"public_id={public_id}&version={version}{api_secret}".encode()).hexdigest()
    return hmac.compare_digest(expected, signature or "")


# --- Non-destructive edits ----------------------------------------------------
# Filters are chains of Cloudinary effects (each its own URL component, so none overrides another).
FILTERS: dict[str, list[str]] = {
    "none": [],
    "vivid": ["e_saturation:45", "e_contrast:12"],
    "warm": ["e_colorize:14,co_rgb:ff8a3d", "e_saturation:12"],
    "cool": ["e_colorize:16,co_rgb:3a8dff", "e_saturation:8"],
    "fade": ["e_saturation:-35", "e_brightness:10", "e_contrast:-12"],
    "mono": ["e_grayscale"],
    "noir": ["e_grayscale", "e_contrast:35"],
    "sepia": ["e_sepia:70"],
}


def clean_edits(kind: str, edits: Optional[dict], duration_s: Optional[float]) -> Optional[dict]:
    """Keeps only valid, in-range edit values. Returns None when nothing is left to apply."""
    if not edits:
        return None
    out: dict = {}
    flt = edits.get("filter")
    if flt in FILTERS and flt != "none":
        out["filter"] = flt
    if kind == "video":
        dur = float(duration_s or 0)
        trim = edits.get("trim")
        if trim and len(trim) == 2:
            start, end = float(trim[0]), float(trim[1])
            if dur and 0 <= start < end <= dur + 0.05 and (end - start) >= 1.0 and (start > 0.05 or end < dur - 0.05):
                out["trim"] = [round(start, 2), round(min(end, dur), 2)]
        if edits.get("mute"):
            out["mute"] = True
        cover = edits.get("cover_s")
        if cover is not None:
            lo, hi = (out["trim"] if "trim" in out else [0.0, dur])
            if lo <= float(cover) <= hi:
                out["cover_s"] = round(float(cover), 2)
    return out or None


def edited_duration(duration_s: Optional[float], edits: Optional[dict]) -> Optional[float]:
    if edits and edits.get("trim"):
        return round(edits["trim"][1] - edits["trim"][0], 2)
    return duration_s


def _pre(kind: str, edits: Optional[dict], *, with_trim: bool = True, with_mute: bool = True) -> str:
    """URL components that come BEFORE resizing: trim, mute, then the filter effects."""
    if not edits:
        return ""
    comps: list[str] = []
    if kind == "video":
        head = []
        if with_trim and edits.get("trim"):
            head += [f"so_{edits['trim'][0]}", f"eo_{edits['trim'][1]}"]
        if with_mute and edits.get("mute"):
            head.append("ac_none")
        if head:
            comps.append(",".join(head))
    comps += FILTERS.get(edits.get("filter") or "none", [])
    return "/".join(comps) + "/" if comps else ""


# --- Delivery URLs -----------------------------------------------------------
def _base(cloud: str, resource: str) -> str:
    return f"https://res.cloudinary.com/{cloud}/{resource}/upload"


def image_url(cloud: str, public_id: str, *, width: int = 1080, blur: bool = False, version: Optional[int] = None, edits: Optional[dict] = None) -> str:
    t = f"w_{width},c_limit,f_auto,q_auto" + (",e_blur:1800,q_30" if blur else "")
    return f"{_base(cloud, 'image')}/{_pre('image', edits)}{t}/{'v%d/' % version if version else ''}{public_id}"


def video_mp4_url(cloud: str, public_id: str, *, width: int = 720, version: Optional[int] = None, edits: Optional[dict] = None) -> str:
    return f"{_base(cloud, 'video')}/{_pre('video', edits)}w_{width},c_limit,f_mp4,vc_auto,q_auto/{'v%d/' % version if version else ''}{public_id}.mp4"


def video_hls_url(cloud: str, public_id: str, *, version: Optional[int] = None, edits: Optional[dict] = None) -> str:
    return f"{_base(cloud, 'video')}/{_pre('video', edits)}sp_auto/{'v%d/' % version if version else ''}{public_id}.m3u8"


def video_poster_url(cloud: str, public_id: str, *, at_s: float = 0.5, width: int = 720, blur: bool = False, version: Optional[int] = None, edits: Optional[dict] = None) -> str:
    if edits and edits.get("cover_s") is not None:
        at_s = float(edits["cover_s"])
    t = f"so_{max(0.0, at_s):.1f},w_{width},c_limit,f_jpg,q_auto" + (",e_blur:1800,q_30" if blur else "")
    return f"{_base(cloud, 'video')}/{_pre('video', edits, with_trim=False, with_mute=False)}{t}/{'v%d/' % version if version else ''}{public_id}.jpg"


def audio_url(cloud: str, public_id: str) -> str:
    return f"{_base(cloud, 'video')}/f_mp3/{public_id}.mp3"


def frame_offsets(duration_s: Optional[float], samples: int) -> list[float]:
    """Evenly spread offsets (never the very first or last instant) at which frames are pulled for the safety check."""
    if not duration_s or duration_s <= 1 or samples <= 1:
        return [0.5]
    return [round(duration_s * (i + 1) / (samples + 1), 2) for i in range(samples)]


def frame_urls_for_check(cloud: str, public_id: str, duration_s: Optional[float], samples: int) -> list[str]:
    return [video_poster_url(cloud, public_id, at_s=o, width=640) for o in frame_offsets(duration_s, samples)]
