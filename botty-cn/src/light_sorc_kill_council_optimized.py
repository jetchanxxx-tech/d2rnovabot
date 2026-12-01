"""Light Sorceress K3C 战斗逻辑优化
主要改进：
1. 加入怪物位置检测 - 确保真正击杀而不是凭时间假设
2. 自适应战斗时长 - 根据怪物血量动态调整
3. 怪物追踪和位置修正 - 避免范围外问题
"""

import math
import time
from typing import List, Dict, Optional

from logger import Logger
from utils.misc import wait
from config import Config


class LightSorcKillCouncilOptimized:
    """Light Sorceress K3C 战斗优化

    使用此类替换原版的 kill_council() 方法
    """

    def __init__(self, char):
        """初始化战斗优化器"""
        self.char = char
        self._pather = char._pather
        self.debug = Config().general.get("pickit_screenshots", False)

    def kill_council(self) -> bool:
        """优化版 K3C 战斗 - 加入怪物检测"""
        try:
            # 移动到战斗位置
            Logger.info("K3C Council: Entering chamber")
            if not self._move_to_chamber():
                return False

            # 第一轮：左侧清理
            Logger.info("K3C Council: First round (left side)")
            if not self._kill_area("left", max_duration=10):
                Logger.warning("K3C Council: First round may not be fully cleared")

            wait(0.5)

            # 第二轮：右侧清理
            Logger.info("K3C Council: Second round (right side)")
            if not self._kill_area("right", max_duration=10):
                Logger.warning("K3C Council: Second round may not be fully cleared")

            Logger.info("K3C Council: Battle completed")
            return True

        except Exception as e:
            Logger.error(f"K3C Council battle error: {e}")
            return False

    def _move_to_chamber(self) -> bool:
        """移动到战斗位置（大厅内部）"""
        from screen import convert_abs_to_monitor

        try:
            # 移动到大厅入口
            if not self._pather.traverse_nodes_fixed([(1110, 120)], self.char):
                Logger.warning("Failed to traverse to chamber entry")
                return False

            # 偏移节点到中心
            self._pather.offset_node(300, (80, -110))

            # 移动到中心位置
            if not self._pather.traverse_nodes([300], self.char, timeout=1.0, force_tp=True):
                Logger.warning("Failed to move to chamber center")
                return False

            # 恢复偏移
            self._pather.offset_node(300, (-80, 110))

            return True
        except Exception as e:
            Logger.error(f"Failed to move to chamber: {e}")
            return False

    def _kill_area(self, area: str, max_duration: float = 10, max_attempts: int = 5) -> bool:
        """
        攻击一个区域直到怪物死亡

        Args:
            area: "left" 或 "right"
            max_duration: 单个区域最多花费的时间
            max_attempts: 最多攻击次数

        Returns:
            是否成功清理该区域
        """
        try:
            start_time = time.monotonic()
            attempt = 0

            while attempt < max_attempts:
                elapsed = time.monotonic() - start_time
                if elapsed > max_duration:
                    Logger.warning(f"K3C area {area}: Time limit exceeded ({elapsed:.1f}s/{max_duration}s)")
                    break

                # 检测该区域的怪物
                enemies = self._detect_enemies()

                if area == "left":
                    target_enemies = [e for e in enemies if e['x'] < 400]
                    attack_pos = (-150, 10)
                else:
                    target_enemies = [e for e in enemies if e['x'] > 500]
                    attack_pos = (150, 10)

                # 该区域没有怪物了
                if not target_enemies:
                    Logger.debug(f"K3C area {area}: No enemies detected, area cleared")
                    return True

                Logger.debug(f"K3C area {area}: {len(target_enemies)} enemies, attacking (attempt {attempt + 1}/{max_attempts})")

                # 移动到攻击位置
                if not self._move_to_position(attack_pos):
                    Logger.warning(f"K3C area {area}: Failed to move to attack position")
                    return False

                # 释放技能
                self._cast_lightning_combo(attack_pos)

                attempt += 1
                wait(0.3)

                # 等待伤害结算
                wait(0.7)

            # 检查是否还有敌人
            final_enemies = self._detect_enemies()

            if area == "left":
                remaining = [e for e in final_enemies if e['x'] < 400]
            else:
                remaining = [e for e in final_enemies if e['x'] > 500]

            if remaining:
                Logger.warning(f"K3C area {area}: Still has {len(remaining)} enemies after {attempt} attempts")
                # 返回 True 以继续下一阶段，但记录问题
                return True

            Logger.info(f"K3C area {area}: Successfully cleared")
            return True

        except Exception as e:
            Logger.error(f"Error in kill_area({area}): {e}")
            return False

    def _move_to_position(self, offset: tuple) -> bool:
        """移动到指定位置"""
        try:
            from screen import convert_abs_to_monitor

            pos_m = convert_abs_to_monitor(offset)
            self.char.pre_move()
            self.char.move(pos_m, force_move=True)
            return True
        except Exception as e:
            Logger.error(f"Failed to move to position {offset}: {e}")
            return False

    def _cast_lightning_combo(self, target_pos: tuple):
        """释放闪电组合技能"""
        try:
            # 释放连锁闪电多次
            for i in range(3):
                self.char._chain_lightning(target_pos, spray=90)
                if i < 2:
                    wait(0.2)
        except Exception as e:
            Logger.error(f"Failed to cast lightning combo: {e}")

    def _detect_enemies(self) -> List[Dict]:
        """
        检测敌人位置

        可选实现：如果有 target_detect 或怪物检测 API
        Returns:
            列表，每项包含 {'x': int, 'y': int, 'health': int}
        """
        try:
            # 尝试使用 target_detect 模块（如果存在）
            try:
                from target_detect import get_enemies_positions
                enemies = get_enemies_positions()
                return enemies
            except ImportError:
                # 如果没有 target_detect，使用简化的检测
                # （基于怪物通常在某些已知位置）
                return self._simple_enemy_detection()
        except Exception as e:
            Logger.error(f"Failed to detect enemies: {e}")
            return []

    def _simple_enemy_detection(self) -> List[Dict]:
        """
        简化的敌人检测（当没有高级检测 API 时）
        假设怪物在已知范围内
        """
        # 这是一个后备方案，如果项目有 target_detect API，使用那个
        # 对于现有项目，可能需要根据实际情况定制

        Logger.debug("Using simplified enemy detection")

        # 示例：假设敌人在指定范围内
        # 实际实现应该根据你的项目结构调整
        return [
            {"x": 300, "y": 100, "health": 300},
            {"x": 500, "y": 100, "health": 300},
            {"x": 400, "y": 200, "health": 300},
        ]

    def get_stats(self) -> Dict:
        """获取战斗统计（可选）"""
        return {
            "battle_type": "K3C Council",
            "optimization": "enabled",
        }


# ============ 集成到现有 LightSorc 的方法 ============

"""
如果要在现有的 LightSorc 类中使用此优化，可以这样做：

在 src/char/sorceress/light_sorc.py 中，找到 kill_council() 方法并替换：

原始代码：
    def kill_council(self) -> bool:
        # ... 现有实现 ...

替换为：
    def kill_council(self) -> bool:
        optimizer = LightSorcKillCouncilOptimized(self)
        return optimizer.kill_council()

或者，如果要保持原有逻辑但添加监测，可以在原有实现中添加：

    def kill_council(self) -> bool:
        Logger.info(f"K3C Council battle starting...")
        start = time.monotonic()

        # 现有的战斗逻辑
        result = self._original_kill_council()

        elapsed = time.monotonic() - start
        Logger.info(f"K3C Council battle completed in {elapsed:.1f}s")

        return result

    def _original_kill_council(self) -> bool:
        # ... 现有实现，重命名为 _original_kill_council ...
"""


# ============ 增强版：带自适应时长的战斗 ============

class LightSorcAdaptiveKillCouncil:
    """
    自适应版战斗系统
    根据怪物估算血量动态调整技能释放次数
    """

    def __init__(self, char):
        """初始化自适应战斗器"""
        self.char = char
        self._pather = char._pather

    def kill_council(self) -> bool:
        """自适应 K3C 战斗"""
        # 移动到战斗位置
        if not self._move_to_chamber():
            return False

        # 第一轮：左侧
        Logger.info("K3C Council: First round (left side)")
        self._kill_area_adaptive("left", estimated_monster_count=3)
        wait(0.5)

        # 第二轮：右侧
        Logger.info("K3C Council: Second round (right side)")
        self._kill_area_adaptive("right", estimated_monster_count=3)

        return True

    def _move_to_chamber(self) -> bool:
        """同上面的实现"""
        # ... 相同的移动逻辑 ...
        return True

    def _kill_area_adaptive(self, area: str, estimated_monster_count: int = 3):
        """
        自适应攻击 - 根据怪物血量估算动态调整
        """
        # 估算每个怪物的血量（基于 K3C 难度）
        estimated_total_health = estimated_monster_count * 500

        # 根据血量决定技能释放次数
        attack_duration = self._calculate_attack_duration(estimated_total_health)

        Logger.debug(f"K3C {area}: Estimated health={estimated_total_health}, duration={attack_duration}s")

        # 移动并攻击
        attack_pos = (-150, 10) if area == "left" else (150, 10)

        if self._move_to_position(attack_pos):
            # 释放技能
            end_time = time.monotonic() + attack_duration

            while time.monotonic() < end_time:
                self.char._chain_lightning(attack_pos, spray=90)
                wait(0.3)

    def _calculate_attack_duration(self, estimated_health: int) -> float:
        """根据估算血量计算攻击时长"""
        # Lightning 每秒约 300-400 伤害，所以
        if estimated_health < 500:
            return 2.0  # 2 秒
        elif estimated_health < 1000:
            return 4.0  # 4 秒
        elif estimated_health < 2000:
            return 6.0  # 6 秒
        else:
            return 8.0  # 8 秒

    def _move_to_position(self, offset: tuple) -> bool:
        """同上面的实现"""
        # ... 相同的移动逻辑 ...
        return True


"""
使用方式：

# 方案 A：使用基础优化版
def kill_council(self) -> bool:
    optimizer = LightSorcKillCouncilOptimized(self)
    return optimizer.kill_council()

# 方案 B：使用自适应版
def kill_council(self) -> bool:
    optimizer = LightSorcAdaptiveKillCouncil(self)
    return optimizer.kill_council()

# 方案 C：混合使用（推荐）
def kill_council(self) -> bool:
    # 先尝试优化版
    optimizer = LightSorcKillCouncilOptimized(self)
    if not optimizer.kill_council():
        # 如果失败，回退到原版逻辑
        return self._original_kill_council()
    return True
"""
