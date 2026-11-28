"""设置 API（V2）：模型切换、BYOK、内置提示词查看。

安全约束：
- API Key 只写不回读，GET 一律返回脱敏掩码
- 提示词只读展示，不可在线修改（保证行为一致性）
"""
import re
from fastapi import APIRouter
from pydantic import BaseModel
from ..db import get_conn
from ..config import PROMPTS_DIR, RUNTIME_SETTING_KEYS, get_runtime_setting

router = APIRouter(prefix="/api/settings", tags=["settings"])

# 预置可选模型（智谱开放平台；标注当前免费额度情况）
AVAILABLE_MODELS = [
    {"id": "glm-4-flash", "name": "GLM-4-Flash", "free": True,
     "note": "免费，速度快，默认推荐"},
    {"id": "glm-4-flash-250414", "name": "GLM-4-Flash-250414", "free": True,
     "note": "免费，Flash 升级版"},
    {"id": "glm-4-air", "name": "GLM-4-Air", "free": False,
     "note": "按量计费，效果更强"},
    {"id": "glm-4-plus", "name": "GLM-4-Plus", "free": False,
     "note": "按量计费，旗舰效果"},
]

PROMPT_META = {
    "generate_board_v1.0.0.md": {"name": "看板生成", "scene": "board"},
    "interpret_v1.0.0.md": {"name": "看板解读", "scene": "interpret"},
    "judge_v1.0.0.md": {"name": "评测裁判", "scene": "eval"},
    "chat_v1.0.0.md": {"name": "对话人设", "scene": "chat"},
    "intent_v1.0.0.md": {"name": "意图分类", "scene": "intent"},
}


class SettingsIn(BaseModel):
    llm_model: str = None
    llm_api_key: str = None
    llm_base_url: str = None


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:4] + "****" + key[-4:]


@router.get("")
def get_settings():
    return {
        "llm_model": get_runtime_setting("llm_model"),
        "llm_base_url": get_runtime_setting("llm_base_url"),
        "api_key_masked": _mask(get_runtime_setting("llm_api_key")),
        "has_api_key": bool(get_runtime_setting("llm_api_key")),
        "available_models": AVAILABLE_MODELS,
    }


@router.put("")
def put_settings(body: SettingsIn):
    updates = []
    for field in ("llm_model", "llm_api_key", "llm_base_url"):
        val = getattr(body, field)
        if val is not None:
            val = val.strip()
            if field == "llm_api_key" and ("****" in val or val == ""):
                continue  # 前端回传掩码或空值视为不修改
            updates.append((field, val))
    if not updates:
        return {"updated": 0}
    with get_conn() as con:
        for key, val in updates:
            con.execute("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES (?,?,CURRENT_TIMESTAMP)",
                        [key, val])
    return {"updated": len(updates),
            "llm_model": get_runtime_setting("llm_model"),
            "api_key_masked": _mask(get_runtime_setting("llm_api_key"))}


@router.get("/models")
def list_models():
    return {"models": AVAILABLE_MODELS}


@router.get("/prompts")
def list_prompts():
    """内置提示词清单（版本+全文，只读）。"""
    items = []
    for f in sorted(PROMPTS_DIR.glob("*.md")):
        meta = PROMPT_META.get(f.name, {"name": f.stem, "scene": "other"})
        ver = "v1.0.0"
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if "prompt_version" in line:
                    ver = line.split(":", 1)[1].strip().strip("->").strip()
                    break
        except Exception:
            pass
        items.append({"file": f.name, "name": meta["name"], "scene": meta["scene"],
                      "version": ver, "content": f.read_text(encoding="utf-8")})
    return {"prompts": items}
