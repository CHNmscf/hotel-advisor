"""离线下载图片并计算内容哈希与 8x8 感知哈希。"""

from __future__ import annotations

import hashlib
import ipaddress
from io import BytesIO
from urllib.parse import urlparse

import httpx
from PIL import Image

from src.visual.image_asset import HotelImageAsset


def _validate_public_image_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("图片地址必须是公开 http/https URL")
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(".local"):
        raise ValueError("图片地址不允许本机地址")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if not address.is_global:
        raise ValueError("图片地址不允许私有或保留地址")


def perceptual_hash(content: bytes) -> str:
    with Image.open(BytesIO(content)) as image:
        gray = image.convert("L").resize((8, 8))
        pixels = list(gray.tobytes())
    average = sum(pixels) / len(pixels)
    bits = "".join("1" if value >= average else "0" for value in pixels)
    return f"{int(bits, 2):016x}"


async def enrich_asset_hashes(
    asset: HotelImageAsset,
    *,
    client: httpx.AsyncClient,
    max_bytes: int = 8 * 1024 * 1024,
) -> HotelImageAsset:
    _validate_public_image_url(asset.image_url)
    chunks: list[bytes] = []
    size = 0
    async with client.stream("GET", asset.image_url, follow_redirects=False) as response:
        response.raise_for_status()
        content_type = response.headers.get("content-type", "")
        if content_type and not content_type.lower().startswith("image/"):
            raise ValueError("URL 返回内容不是图片")
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > max_bytes:
                raise ValueError("图片超过允许大小")
            chunks.append(chunk)
    content = b"".join(chunks)
    with Image.open(BytesIO(content)) as image:
        resolution = f"{image.width}x{image.height}"
    return asset.model_copy(
        update={
            "content_hash": hashlib.sha256(content).hexdigest(),
            "perceptual_hash": perceptual_hash(content),
            "resolution": resolution,
        }
    )
