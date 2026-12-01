"""
D2R 拾取物品配置 GUI 工具
允许用户可视化地配置拾取规则
"""
import sys
import json
from pathlib import Path
from typing import List, Dict, Optional

try:
    from PyQt6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QTableWidget, QTableWidgetItem, QPushButton, QComboBox, QLineEdit,
        QLabel, QCheckBox, QSpinBox, QDoubleSpinBox, QFileDialog,
        QMessageBox, QTabWidget, QDialog, QSplitter, QHeaderView,
        QMenu, QContextMenuPolicy, QInputDialog
    )
    from PyQt6.QtCore import Qt, pyqtSignal, QTimer
    from PyQt6.QtGui import QFont, QColor, QIcon, QKeySequence
except ImportError:
    print("Error: PyQt6 is required. Install with: pip install PyQt6")
    sys.exit(1)

from d2r_cn.item_database import ItemDatabase
from logger import Logger


class ItemPickupConfigDialog(QDialog):
    """添加/编辑拾取规则对话框"""

    def __init__(self, parent=None, item_db: ItemDatabase = None, existing_rule: Dict = None):
        super().__init__(parent)
        self.item_db = item_db
        self.existing_rule = existing_rule or {}
        self.result = None

        self.init_ui()
        self.load_data()

    def init_ui(self):
        """初始化 UI"""
        self.setWindowTitle("配置拾取规则")
        self.setModal(True)
        self.setGeometry(100, 100, 600, 400)

        layout = QVBoxLayout()

        # 物品名称选择
        name_layout = QHBoxLayout()
        name_layout.addWidget(QLabel("物品名称:"))
        self.item_name_input = QLineEdit()
        self.item_name_combo = QComboBox()
        self.item_name_combo.setEditable(True)
        name_layout.addWidget(self.item_name_combo)
        layout.addLayout(name_layout)

        # 物品品质
        quality_layout = QHBoxLayout()
        quality_layout.addWidget(QLabel("物品品质:"))
        self.quality_combo = QComboBox()
        self.quality_combo.addItems(["Any", "Normal", "Magic", "Rare", "Set", "Unique", "Crafted"])
        quality_layout.addWidget(self.quality_combo)
        layout.addLayout(quality_layout)

        # 最小属性数
        min_props_layout = QHBoxLayout()
        min_props_layout.addWidget(QLabel("最小属性数:"))
        self.min_props_spin = QSpinBox()
        self.min_props_spin.setRange(0, 6)
        min_props_layout.addWidget(self.min_props_spin)
        layout.addLayout(min_props_layout)

        # 拾取优先级
        priority_layout = QHBoxLayout()
        priority_layout.addWidget(QLabel("优先级 (1-10):"))
        self.priority_spin = QSpinBox()
        self.priority_spin.setRange(1, 10)
        self.priority_spin.setValue(5)
        priority_layout.addWidget(self.priority_spin)
        layout.addLayout(priority_layout)

        # 启用/禁用
        self.enabled_check = QCheckBox("启用此规则")
        self.enabled_check.setChecked(True)
        layout.addWidget(self.enabled_check)

        # 注释
        comment_layout = QHBoxLayout()
        comment_layout.addWidget(QLabel("注释:"))
        self.comment_input = QLineEdit()
        self.comment_input.setPlaceholderText("可选：规则说明")
        comment_layout.addWidget(self.comment_input)
        layout.addLayout(comment_layout)

        layout.addStretch()

        # 按钮
        button_layout = QHBoxLayout()
        ok_btn = QPushButton("确定")
        cancel_btn = QPushButton("取消")
        ok_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        button_layout.addWidget(ok_btn)
        button_layout.addWidget(cancel_btn)
        layout.addLayout(button_layout)

        self.setLayout(layout)

    def load_data(self):
        """加载物品数据和已有规则"""
        if self.item_db:
            items = self.item_db.get_all_item_names(language="zh")
            self.item_name_combo.addItems(items)

        if self.existing_rule:
            self.item_name_combo.setCurrentText(self.existing_rule.get("name", ""))
            self.quality_combo.setCurrentText(self.existing_rule.get("quality", "Any"))
            self.min_props_spin.setValue(self.existing_rule.get("min_props", 0))
            self.priority_spin.setValue(self.existing_rule.get("priority", 5))
            self.enabled_check.setChecked(self.existing_rule.get("enabled", True))
            self.comment_input.setText(self.existing_rule.get("comment", ""))

    def get_rule(self) -> Dict:
        """获取配置的规则"""
        return {
            "name": self.item_name_combo.currentText(),
            "quality": self.quality_combo.currentText(),
            "min_props": self.min_props_spin.value(),
            "priority": self.priority_spin.value(),
            "enabled": self.enabled_check.isChecked(),
            "comment": self.comment_input.text(),
        }


class ItemPickupConfigGUI(QMainWindow):
    """主 GUI 窗口"""

    def __init__(self):
        super().__init__()
        self.item_db = ItemDatabase(language="zh")
        self.pickup_rules: List[Dict] = []
        self.config_file = Path("config/pickup_config.json")

        self.init_ui()
        self.load_config()

    def init_ui(self):
        """初始化 UI"""
        self.setWindowTitle("D2R 拾取物品配置工具")
        self.setGeometry(100, 100, 1000, 600)

        # 创建中心 Widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout()

        # 创建标签页
        tabs = QTabWidget()

        # 标签 1：拾取规则配置
        self.rules_tab = self.create_rules_tab()
        tabs.addTab(self.rules_tab, "拾取规则")

        # 标签 2：物品数据库
        self.items_tab = self.create_items_tab()
        tabs.addTab(self.items_tab, "物品数据库")

        # 标签 3：统计信息
        self.stats_tab = self.create_stats_tab()
        tabs.addTab(self.stats_tab, "统计信息")

        main_layout.addWidget(tabs)

        # 底部状态栏
        status_layout = QHBoxLayout()
        self.status_label = QLabel("就绪")
        status_layout.addWidget(self.status_label)
        status_layout.addStretch()
        main_layout.addLayout(status_layout)

        central_widget.setLayout(main_layout)

        # 创建菜单栏
        self.create_menu_bar()

    def create_rules_tab(self) -> QWidget:
        """创建规则配置标签"""
        widget = QWidget()
        layout = QVBoxLayout()

        # 规则表格
        self.rules_table = QTableWidget()
        self.rules_table.setColumnCount(6)
        self.rules_table.setHorizontalHeaderLabels([
            "物品名称", "品质", "最小属性", "优先级", "启用", "注释"
        ])
        self.rules_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.rules_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.rules_table.customContextMenuRequested.connect(self.show_table_context_menu)

        layout.addWidget(self.rules_table)

        # 按钮
        btn_layout = QHBoxLayout()
        add_btn = QPushButton("添加规则")
        add_btn.clicked.connect(self.add_rule)
        edit_btn = QPushButton("编辑规则")
        edit_btn.clicked.connect(self.edit_rule)
        delete_btn = QPushButton("删除规则")
        delete_btn.clicked.connect(self.delete_rule)
        import_btn = QPushButton("导入规则")
        import_btn.clicked.connect(self.import_rules)
        export_btn = QPushButton("导出规则")
        export_btn.clicked.connect(self.export_rules)

        btn_layout.addWidget(add_btn)
        btn_layout.addWidget(edit_btn)
        btn_layout.addWidget(delete_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(import_btn)
        btn_layout.addWidget(export_btn)

        layout.addLayout(btn_layout)

        widget.setLayout(layout)
        return widget

    def create_items_tab(self) -> QWidget:
        """创建物品数据库标签"""
        widget = QWidget()
        layout = QVBoxLayout()

        # 搜索框
        search_layout = QHBoxLayout()
        search_layout.addWidget(QLabel("搜索物品:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("输入物品名称关键词...")
        self.search_input.textChanged.connect(self.search_items)
        search_layout.addWidget(self.search_input)
        layout.addLayout(search_layout)

        # 物品列表
        self.items_table = QTableWidget()
        self.items_table.setColumnCount(2)
        self.items_table.setHorizontalHeaderLabels(["英文名称", "中文名称"])
        self.items_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.items_table)

        widget.setLayout(layout)
        return widget

    def create_stats_tab(self) -> QWidget:
        """创建统计信息标签"""
        widget = QWidget()
        layout = QVBoxLayout()

        # 统计文本
        self.stats_text = QLabel()
        self.stats_text.setFont(QFont("Courier", 10))
        self.stats_text.setText(self.get_stats_text())

        layout.addWidget(self.stats_text)
        layout.addStretch()

        # 刷新按钮
        refresh_btn = QPushButton("刷新统计")
        refresh_btn.clicked.connect(self.refresh_stats)
        layout.addWidget(refresh_btn)

        widget.setLayout(layout)
        return widget

    def create_menu_bar(self):
        """创建菜单栏"""
        menubar = self.menuBar()

        # 文件菜单
        file_menu = menubar.addMenu("文件")
        save_action = file_menu.addAction("保存配置")
        save_action.setShortcut(QKeySequence.StandardKey.Save)
        save_action.triggered.connect(self.save_config)

        load_action = file_menu.addAction("加载配置")
        load_action.setShortcut(QKeySequence.StandardKey.Open)
        load_action.triggered.connect(self.load_config)

        file_menu.addSeparator()
        exit_action = file_menu.addAction("退出")
        exit_action.triggered.connect(self.close)

        # 编辑菜单
        edit_menu = menubar.addMenu("编辑")
        clear_action = edit_menu.addAction("清空所有规则")
        clear_action.triggered.connect(self.clear_all_rules)

        # 帮助菜单
        help_menu = menubar.addMenu("帮助")
        about_action = help_menu.addAction("关于")
        about_action.triggered.connect(self.show_about)

    def add_rule(self):
        """添加新规则"""
        dialog = ItemPickupConfigDialog(self, self.item_db)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            rule = dialog.get_rule()
            self.pickup_rules.append(rule)
            self.refresh_rules_table()
            self.status_label.setText(f"已添加规则: {rule['name']}")

    def edit_rule(self):
        """编辑选中的规则"""
        current_row = self.rules_table.currentRow()
        if current_row < 0:
            QMessageBox.warning(self, "警告", "请先选择一条规则")
            return

        rule = self.pickup_rules[current_row]
        dialog = ItemPickupConfigDialog(self, self.item_db, rule)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.pickup_rules[current_row] = dialog.get_rule()
            self.refresh_rules_table()
            self.status_label.setText("规则已更新")

    def delete_rule(self):
        """删除选中的规则"""
        current_row = self.rules_table.currentRow()
        if current_row < 0:
            QMessageBox.warning(self, "警告", "请先选择一条规则")
            return

        rule = self.pickup_rules[current_row]
        reply = QMessageBox.question(
            self, "确认删除", f"确定要删除规则 '{rule['name']}' 吗?"
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.pickup_rules.pop(current_row)
            self.refresh_rules_table()
            self.status_label.setText("规则已删除")

    def show_table_context_menu(self, pos):
        """显示表格右键菜单"""
        menu = QMenu()
        menu.addAction("编辑", self.edit_rule)
        menu.addAction("删除", self.delete_rule)
        menu.exec(self.rules_table.mapToGlobal(pos))

    def search_items(self):
        """搜索物品"""
        keyword = self.search_input.text().strip()
        self.items_table.setRowCount(0)

        if not keyword:
            return

        items = self.item_db.search_items(keyword, language="zh")
        self.items_table.setRowCount(len(items))

        for row, zh_name in enumerate(items):
            en_name = self.item_db.translate_item_name(zh_name, source="zh", target="en")
            self.items_table.setItem(row, 0, QTableWidgetItem(en_name))
            self.items_table.setItem(row, 1, QTableWidgetItem(zh_name))

    def refresh_rules_table(self):
        """刷新规则表格"""
        self.rules_table.setRowCount(len(self.pickup_rules))

        for row, rule in enumerate(self.pickup_rules):
            self.rules_table.setItem(row, 0, QTableWidgetItem(rule["name"]))
            self.rules_table.setItem(row, 1, QTableWidgetItem(rule["quality"]))
            self.rules_table.setItem(row, 2, QTableWidgetItem(str(rule["min_props"])))
            self.rules_table.setItem(row, 3, QTableWidgetItem(str(rule["priority"])))

            enabled_item = QTableWidgetItem("✓" if rule["enabled"] else "✗")
            self.rules_table.setItem(row, 4, enabled_item)

            self.rules_table.setItem(row, 5, QTableWidgetItem(rule.get("comment", "")))

    def save_config(self):
        """保存配置到文件"""
        try:
            self.config_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self.pickup_rules, f, ensure_ascii=False, indent=2)
            self.status_label.setText(f"配置已保存: {self.config_file}")
            QMessageBox.information(self, "成功", "配置已保存")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存配置失败: {e}")

    def load_config(self):
        """从文件加载配置"""
        try:
            if self.config_file.exists():
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    self.pickup_rules = json.load(f)
                self.refresh_rules_table()
                self.status_label.setText(f"配置已加载: {len(self.pickup_rules)} 条规则")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"加载配置失败: {e}")

    def import_rules(self):
        """导入规则文件"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择规则文件", "", "JSON 文件 (*.json)"
        )
        if file_path:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    imported_rules = json.load(f)
                self.pickup_rules.extend(imported_rules)
                self.refresh_rules_table()
                self.status_label.setText(f"已导入 {len(imported_rules)} 条规则")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"导入失败: {e}")

    def export_rules(self):
        """导出规则到文件"""
        file_path, _ = QFileDialog.getSaveFileName(
            self, "保存规则文件", "", "JSON 文件 (*.json)"
        )
        if file_path:
            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    json.dump(self.pickup_rules, f, ensure_ascii=False, indent=2)
                self.status_label.setText(f"规则已导出: {file_path}")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"导出失败: {e}")

    def clear_all_rules(self):
        """清空所有规则"""
        reply = QMessageBox.question(self, "确认清空", "确定要清空所有规则吗?")
        if reply == QMessageBox.StandardButton.Yes:
            self.pickup_rules.clear()
            self.refresh_rules_table()
            self.status_label.setText("所有规则已清空")

    def refresh_stats(self):
        """刷新统计信息"""
        self.stats_text.setText(self.get_stats_text())

    def get_stats_text(self) -> str:
        """获取统计文本"""
        total_items = len(self.item_db.items)
        total_affixes = len(self.item_db.affixes)
        total_runes = len(self.item_db.runes)
        total_rules = len(self.pickup_rules)
        enabled_rules = len([r for r in self.pickup_rules if r["enabled"]])

        stats_text = f"""
物品数据库统计：
  - 物品总数: {total_items}
  - 词缀总数: {total_affixes}
  - 符文总数: {total_runes}

拾取规则统计：
  - 总规则数: {total_rules}
  - 启用规则: {enabled_rules}
  - 禁用规则: {total_rules - enabled_rules}

规则优先级分布：
{self.get_priority_distribution()}
        """
        return stats_text

    def get_priority_distribution(self) -> str:
        """获取优先级分布"""
        from collections import Counter
        priorities = Counter([r["priority"] for r in self.pickup_rules])
        if not priorities:
            return "  (无规则)"

        lines = []
        for priority in sorted(priorities.keys()):
            count = priorities[priority]
            lines.append(f"  - 优先级 {priority}: {count} 条")
        return "\n".join(lines)

    def show_about(self):
        """显示关于对话框"""
        QMessageBox.information(
            self, "关于",
            "D2R 拾取物品配置工具 v1.0\n\n"
            "支持配置和管理 Diablo 2 Resurrected 拾取规则\n\n"
            "功能：\n"
            "- 可视化配置拾取规则\n"
            "- 物品数据库搜索\n"
            "- 规则导入/导出\n"
            "- 中英文物品名转换"
        )


def main():
    """主函数"""
    app = QApplication(sys.argv)
    window = ItemPickupConfigGUI()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
