"""面板（桌宠对话页）的讨凶场景：定点指令 + 出站校验 + 兜底。

面板不经过伴侣插件，所以 QQ 侧那套 ScoldFix 管不到它，这里补一份同规则的。
"""

import random
import re

SCOLD_REQUEST = re.compile(r"(想被骂|要被骂|求骂|骂我|骂骂我|凶我|训我|批评我|凶两句)")
WORDS = ("笨蛋", "小坏蛋", "哼", "欠揍", "讨打", "咬你", "再这样", "不许", "烦")
BANNED = ("妈妈", "抱", "哄睡", "被窝", "乖", "省心", "眼睛", "屏幕", "早点睡", "撒娇",
          "作息", "过分", "该骂", "不像话")
FALLBACKS = (
    "……真是的，非要我说这种话。\n笨蛋，大半夜不睡跑来讨凶。\n……说完了。",
    "……唔，真要我说呀。\n小坏蛋，就你事多。\n……好了，不许再要了。",
    "……行吧。\n笨蛋，再这样我要生气了哦。\n……凶完了，脸都热了。",
)


def is_scold_request(text: str) -> bool:
    return bool(text) and bool(SCOLD_REQUEST.search(str(text)))


def scold_instruction() -> str:
    return ("【本轮】对方在讨你凶他（撒娇玩闹）。用「我」自称，不用「妈妈」；"
            "必须真凶一句，句子里要出现「笨蛋」或「小坏蛋」；"
            "不要说「凶不出来」「就当撒娇」；不哄睡、不提醒护眼、不让对方靠过来；"
            "两句话以内，凶完立刻害羞收住。")


def valid_scold(text: str) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    if any(word in text for word in BANNED):
        return False
    if not any(word in text for word in WORDS):
        return False
    return len([s for s in re.split(r"[。！？!?\n]", text) if s.strip()]) <= 3


def scold_fallback() -> str:
    return random.choice(FALLBACKS)
