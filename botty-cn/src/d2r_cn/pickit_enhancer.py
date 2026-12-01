"""
改进的拾取模块 - 集成 ItemDatabase，性能优化
"""
from d2r_cn.item_database import ItemDatabase


class PickitEnhancer:
    """
    拾取性能增强器
    - 物品名称自动转换 (英←→中文)
    - 改进缓存策略 (基于物品名而非 ID)
    - 增加重试次数和等待时间
    """

    def __init__(self, language: str = "zh"):
        """
        初始化增强器

        Args:
            language: 目标语言 "en" 或 "zh"
        """
        self.db = ItemDatabase(language)
        self.language = language

        # 改进的缓存：基于物品名 (BaseItem) 而非 ID
        self.item_name_cache = {}  # {item_base_name: should_pickup}

        # 增加重试参数
        self.max_retries = 3  # 原为 1，现改为 3
        self.base_wait = (0.5, 0.7)  # 原为 (0.25, 0.35)，现增加

        # 统计信息
        self.stats = {
            "total_items": 0,
            "translated_items": 0,
            "cache_hits": 0,
            "cache_misses": 0,
        }

    def translate_item_for_pickup(self, item_dict: dict) -> dict:
        """
        为拾取准备物品数据 - 自动转换物品名称为英文
        这样 BNIP 规则可以正确匹配

        Args:
            item_dict: OCR 识别的物品字典

        Returns:
            转换后的物品字典 (统一为英文)
        """
        item_dict = item_dict.copy()
        self.stats["total_items"] += 1

        # 转换物品名称为英文 (BNIP 规则基于英文)
        if "Name" in item_dict:
            original_name = item_dict["Name"]
            translated_name = self.db.translate_item_name(original_name, source="auto", target="en")

            if original_name != translated_name:
                self.stats["translated_items"] += 1
                item_dict["Name"] = translated_name

        # 转换 BaseItem 名称
        if "BaseItem" in item_dict and isinstance(item_dict["BaseItem"], dict):
            if "DisplayName" in item_dict["BaseItem"]:
                orig_display = item_dict["BaseItem"]["DisplayName"]
                item_dict["BaseItem"]["DisplayName"] = self.db.translate_item_name(
                    orig_display, source="auto", target="en"
                )

        return item_dict

    def get_cache_key(self, item_dict: dict) -> str:
        """
        生成缓存 key
        改进策略：使用物品基础名 (不变)，而不是 ID (易变)
        """
        # 优先使用 BaseItem DisplayName (更稳定)
        if "BaseItem" in item_dict and isinstance(item_dict["BaseItem"], dict):
            base_name = item_dict["BaseItem"].get("DisplayName", "")
            if base_name:
                return base_name.lower().strip()

        # 其次使用 Name
        if "Name" in item_dict:
            return item_dict["Name"].lower().strip()

        # 最后使用 ID
        return str(item_dict.get("ID", "unknown"))

    def should_pickup_with_cache(self, item_dict: dict, should_pickup_fn) -> Tuple[bool, str]:
        """
        使用改进的缓存检查是否应该拾取物品

        Args:
            item_dict: 物品字典
            should_pickup_fn: BNIP 规则判断函数 (应该是 bnip.actions.should_pickup)

        Returns:
            (是否应该拾取, 规则表达式)
        """
        # 先转换物品名称
        item_dict = self.translate_item_for_pickup(item_dict)

        # 检查缓存
        cache_key = self.get_cache_key(item_dict)

        if cache_key in self.item_name_cache:
            self.stats["cache_hits"] += 1
            return self.item_name_cache[cache_key], ""

        # 缓存未命中，执行 BNIP 规则判断
        self.stats["cache_misses"] += 1
        should_pickup, raw_expr = should_pickup_fn(item_dict)

        # 缓存结果
        self.item_name_cache[cache_key] = should_pickup

        return should_pickup, raw_expr

    def get_retry_params(self) -> Tuple[int, Tuple[float, float]]:
        """获取改进后的重试参数"""
        return self.max_retries, self.base_wait

    def get_stats(self) -> dict:
        """获取性能统计"""
        total = self.stats["total_items"]
        if total == 0:
            cache_hit_rate = 0
        else:
            cache_hit_rate = self.stats["cache_hits"] / (self.stats["cache_hits"] + self.stats["cache_misses"]) \
                if (self.stats["cache_hits"] + self.stats["cache_misses"]) > 0 else 0

        return {
            "total_items": total,
            "translated_items": self.stats["translated_items"],
            "cache_hits": self.stats["cache_hits"],
            "cache_misses": self.stats["cache_misses"],
            "cache_hit_rate": f"{cache_hit_rate:.1%}",
            "cache_size": len(self.item_name_cache),
            "translation_rate": f"{self.stats['translated_items'] / max(1, total):.1%}",
        }

    def clear_cache(self):
        """清空缓存"""
        self.item_name_cache.clear()
        self.stats = {
            "total_items": 0,
            "translated_items": 0,
            "cache_hits": 0,
            "cache_misses": 0,
        }
