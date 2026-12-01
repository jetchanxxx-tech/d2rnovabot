"""拾取配置系统
支持基于 LootKind 分类的拾取规则配置
"""

import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Dict, Optional

from cn_support import LootKind
from logger import Logger


@dataclass
class PickupRule:
    """单条拾取规则"""
    enabled: bool  # 是否启用
    kind: str  # LootKind: GOLD, RUNE, UNIQUE_EQUIPMENT, FULL_REJUV, etc.
    name: str  # 显示名称（中文）
    priority: int  # 优先级 (1-10, 10 最高)
    min_value: int  # 最小值 (金币数量、等级等)
    comment: str  # 备注说明

    def to_dict(self) -> Dict:
        """转换为字典"""
        return asdict(self)

    @staticmethod
    def from_dict(data: Dict) -> "PickupRule":
        """从字典创建"""
        return PickupRule(**data)


class PickupConfigModel:
    """拾取配置管理"""

    def __init__(self, path: Optional[Path] = None):
        """
        初始化配置模型

        Args:
            path: 配置文件路径，默认为 profile_root() / "pickup-config.json"
        """
        if path is None:
            from cn_runtime import profile_root
            path = profile_root() / "pickup-config.json"

        self.path = Path(path)
        self.rules: List[PickupRule] = []
        self._init_defaults()

    def _init_defaults(self):
        """初始化默认规则"""
        self.rules = [
            PickupRule(True, "GOLD", "金币", 10, 5000, "高优先级金币"),
            PickupRule(True, "RUNE", "符文", 9, 0, "所有符文"),
            PickupRule(True, "UNIQUE_EQUIPMENT", "独特装备", 8, 0, "高等独特装备"),
            PickupRule(True, "FULL_REJUV", "满复兴", 7, 0, "满复兴药剂（腰带）"),
            PickupRule(False, "MAGIC_EQUIPMENT", "魔法装备", 3, 0, "禁用（占空间）"),
        ]

    def load(self) -> List[PickupRule]:
        """加载配置文件"""
        if not self.path.exists():
            Logger.info(f"Pickup config not found, using defaults: {self.path}")
            self._init_defaults()
            return self.rules

        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    self.rules = [PickupRule.from_dict(r) for r in data]
                    Logger.info(f"Loaded {len(self.rules)} pickup rules from {self.path}")
                    return self.rules
        except Exception as e:
            Logger.error(f"Failed to load pickup config: {e}, using defaults")

        self._init_defaults()
        return self.rules

    def save(self):
        """保存配置到文件"""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = [r.to_dict() for r in self.rules]
            with open(self.path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            Logger.info(f"Saved {len(self.rules)} pickup rules to {self.path}")
        except Exception as e:
            Logger.error(f"Failed to save pickup config: {e}")

    def add_rule(self, rule: PickupRule):
        """添加规则"""
        self.rules.append(rule)
        self.save()
        Logger.debug(f"Added pickup rule: {rule.name}")

    def delete_rule(self, index: int):
        """删除规则"""
        if 0 <= index < len(self.rules):
            removed = self.rules.pop(index)
            self.save()
            Logger.debug(f"Deleted pickup rule: {removed.name}")

    def edit_rule(self, index: int, rule: PickupRule):
        """编辑规则"""
        if 0 <= index < len(self.rules):
            self.rules[index] = rule
            self.save()
            Logger.debug(f"Edited pickup rule: {rule.name}")

    def get_rule_for_kind(self, kind: str) -> Optional[PickupRule]:
        """获取指定 LootKind 的规则"""
        for rule in self.rules:
            if rule.kind == kind and rule.enabled:
                return rule
        return None

    def should_pickup(self, item_kind: str, item_value: int = 0) -> bool:
        """判断是否应该拾取"""
        rule = self.get_rule_for_kind(item_kind)
        if not rule:
            return False

        # 检查最小值限制
        if item_value > 0 and rule.min_value > 0:
            return item_value >= rule.min_value

        return True

    def get_all_rules(self) -> List[PickupRule]:
        """获取所有规则"""
        return self.rules.copy()

    def get_enabled_rules(self) -> List[PickupRule]:
        """获取启用的规则"""
        return [r for r in self.rules if r.enabled]

    def set_rule_enabled(self, index: int, enabled: bool):
        """启用/禁用规则"""
        if 0 <= index < len(self.rules):
            self.rules[index].enabled = enabled
            self.save()

    def reset_to_defaults(self):
        """重置为默认规则"""
        self._init_defaults()
        self.save()
        Logger.info("Pickup rules reset to defaults")

    def export_to_file(self, filepath: Path):
        """导出配置到文件"""
        try:
            filepath.parent.mkdir(parents=True, exist_ok=True)
            data = [r.to_dict() for r in self.rules]
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            Logger.info(f"Exported pickup config to {filepath}")
        except Exception as e:
            Logger.error(f"Failed to export pickup config: {e}")

    def import_from_file(self, filepath: Path):
        """从文件导入配置"""
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    self.rules = [PickupRule.from_dict(r) for r in data]
                    self.save()
                    Logger.info(f"Imported {len(self.rules)} pickup rules from {filepath}")
        except Exception as e:
            Logger.error(f"Failed to import pickup config: {e}")

    def __str__(self) -> str:
        """字符串表示"""
        lines = ["Pickup Configuration:"]
        for i, rule in enumerate(self.rules):
            status = "✓" if rule.enabled else "✗"
            lines.append(f"  {i + 1}. [{status}] {rule.name} (priority: {rule.priority}, min_value: {rule.min_value})")
        return "\n".join(lines)
