"""
D2R 物品数据库类 - 支持英文和中文物品名转换
"""
import json
from pathlib import Path
from functools import lru_cache
from typing import Dict, Optional, List, Tuple
from logger import Logger


class ItemDatabase:
    """
    加载并管理 D2R 物品数据库，支持多语言转换
    包含物品名称、词缀、符文等数据
    """

    def __init__(self, language: str = "en"):
        """
        初始化物品数据库

        Args:
            language: 目标语言 "en" (英文) 或 "zh" (中文)
        """
        self.language = language
        self.base_path = Path("assets/mods/botty/botty.mpq/data/local/lng/strings")

        # 加载所有数据
        self.items: List[Dict] = self._load_json("item-names.json")
        self.affixes: List[Dict] = self._load_json("item-nameaffixes.json")
        self.runes: List[Dict] = self._load_json("item-runes.json")

        # 建立查询索引
        self.en_to_zh_items: Dict[str, str] = {}
        self.zh_to_en_items: Dict[str, str] = {}
        self.en_to_zh_affixes: Dict[str, str] = {}
        self.zh_to_en_affixes: Dict[str, str] = {}
        self.en_to_zh_runes: Dict[str, str] = {}
        self.zh_to_en_runes: Dict[str, str] = {}

        # 建立索引映射
        self._build_mappings()

        Logger.info(f"ItemDatabase initialized. Language: {language}")
        Logger.info(f"Loaded {len(self.items)} items, {len(self.affixes)} affixes, {len(self.runes)} runes")

    def _load_json(self, filename: str) -> List[Dict]:
        """加载 JSON 文件"""
        try:
            filepath = self.base_path / filename
            with open(filepath, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            Logger.error(f"Failed to load {filename}: {e}")
            return []

    def _build_mappings(self):
        """建立英文←→中文的映射表"""
        # 物品名称映射
        for item in self.items:
            en = item.get("enUS", "").strip()
            zh = item.get("zhCN", "").strip()
            if en and zh:
                self.en_to_zh_items[en] = zh
                self.zh_to_en_items[zh] = en

        # 词缀映射
        for affix in self.affixes:
            en = affix.get("enUS", "").strip()
            zh = affix.get("zhCN", "").strip()
            if en and zh:
                self.en_to_zh_affixes[en] = zh
                self.zh_to_en_affixes[zh] = en

        # 符文映射
        for rune in self.runes:
            en = rune.get("enUS", "").strip()
            zh = rune.get("zhCN", "").strip()
            if en and zh:
                self.en_to_zh_runes[en] = zh
                self.zh_to_en_runes[zh] = en

    @lru_cache(maxsize=10000)
    def translate_item_name(self, name: str, source: str = "auto", target: str = "auto") -> str:
        """
        翻译物品名称

        Args:
            name: 物品名称
            source: 源语言 "en"/"zh"/"auto" (自动检测)
            target: 目标语言 "en"/"zh"/"auto" (根据 self.language)

        Returns:
            翻译后的物品名称
        """
        name = name.strip()
        if not name:
            return name

        # 自动检测源语言
        if source == "auto":
            source = "zh" if self._is_chinese(name) else "en"

        # 确定目标语言
        if target == "auto":
            target = self.language

        # 如果源和目标相同，直接返回
        if source == target:
            return name

        # 执行翻译
        if source == "en" and target == "zh":
            return self.en_to_zh_items.get(name, name)
        elif source == "zh" and target == "en":
            return self.zh_to_en_items.get(name, name)

        return name

    @lru_cache(maxsize=5000)
    def translate_affix(self, affix: str, source: str = "auto", target: str = "auto") -> str:
        """翻译物品词缀"""
        affix = affix.strip()
        if not affix:
            return affix

        if source == "auto":
            source = "zh" if self._is_chinese(affix) else "en"

        if target == "auto":
            target = self.language

        if source == target:
            return affix

        if source == "en" and target == "zh":
            return self.en_to_zh_affixes.get(affix, affix)
        elif source == "zh" and target == "en":
            return self.zh_to_en_affixes.get(affix, affix)

        return affix

    @lru_cache(maxsize=1000)
    def translate_rune(self, rune: str, source: str = "auto", target: str = "auto") -> str:
        """翻译符文名称"""
        rune = rune.strip()
        if not rune:
            return rune

        if source == "auto":
            source = "zh" if self._is_chinese(rune) else "en"

        if target == "auto":
            target = self.language

        if source == target:
            return rune

        if source == "en" and target == "zh":
            return self.en_to_zh_runes.get(rune, rune)
        elif source == "zh" and target == "en":
            return self.zh_to_en_runes.get(rune, rune)

        return rune

    @staticmethod
    def _is_chinese(text: str) -> bool:
        """检查文本是否包含中文字符"""
        for char in text:
            code_point = ord(char)
            if 0x4E00 <= code_point <= 0x9FFF:  # CJK 统一表意文字
                return True
        return False

    def get_all_item_names(self, language: Optional[str] = None) -> List[str]:
        """获取所有物品名称"""
        lang = language or self.language
        if lang == "zh":
            return list(self.zh_to_en_items.keys())
        else:
            return list(self.en_to_zh_items.keys())

    def get_all_affixes(self, language: Optional[str] = None) -> List[str]:
        """获取所有词缀"""
        lang = language or self.language
        if lang == "zh":
            return list(self.zh_to_en_affixes.keys())
        else:
            return list(self.en_to_zh_affixes.keys())

    def get_all_runes(self, language: Optional[str] = None) -> List[str]:
        """获取所有符文"""
        lang = language or self.language
        if lang == "zh":
            return list(self.zh_to_en_runes.keys())
        else:
            return list(self.en_to_zh_runes.keys())

    def search_items(self, keyword: str, language: Optional[str] = None) -> List[str]:
        """
        搜索物品名称

        Args:
            keyword: 搜索关键词
            language: 搜索语言 "en"/"zh"

        Returns:
            匹配的物品名称列表
        """
        lang = language or self.language
        keyword = keyword.lower().strip()

        if lang == "zh":
            candidates = self.zh_to_en_items.keys()
        else:
            candidates = self.en_to_zh_items.keys()

        return [item for item in candidates if keyword in item.lower()]

    def get_item_by_key(self, key: str) -> Optional[Dict]:
        """通过 Key 获取物品完整信息"""
        for item in self.items:
            if item.get("Key") == key:
                return item
        return None
