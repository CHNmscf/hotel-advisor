"""每日离线检查酒店 OTA/内容平台落地链接。"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.outbound.link_checker import check_all
from src.outbound.repository import get_outbound_repository

if __name__ == "__main__":
    print(json.dumps(asyncio.run(check_all(get_outbound_repository()))))
