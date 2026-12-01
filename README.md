# D2R Nova Bot · Botty CN

Windows x64中文GUI实验版，用于《暗黑破坏神2：重制版》中文客户端的新星女巫KP / K3C线路。

**当前发行版：0.2.4-cn.20261202.1；核心日志版本：0.2.4。**

[下载安装包与使用文档](https://github.com/jetchanxxx-tech/d2rnovabot/releases/tag/v0.2.4-cn.20261202.1)

> 实验软件，可能造成账号处罚、角色死亡、物品损失或误判。未完成本版实机、长跑和跨机器验收。不保证不封号或稳定挂机，不包含游戏、账号或游戏授权。

## 普通用户：安装运行

1. 在上方发行页下载安装包及`SHA256SUMS.txt`，核对哈希后按向导安装。
2. 默认安装到`%LOCALAPPDATA%\Programs\BottyCN`，自带运行库与OCR，无需另装Python。
3. 阅读[完整使用说明](docs/安装版使用说明.md)，检查游戏客户区1280×720、技能快捷键、实际游戏目录和背包锁格。
4. 先运行安装目录的离线自检，再有人看守地选择一轮试跑。GUI默认停止，不会自动开游戏或登录。
5. 覆盖安装保留旧配置、profiles、log和恢复状态；不要用空状态覆盖待处理尸体/转存记录，也不要同时运行两个版本。

## 本版K3C变化

- TP到227：连续新星5秒。
- TP到用户红十字（内部230）：检测附近可见敌人；有敌人或不确定时每段补刀1秒，累计最多5秒，段间复查。
- 两轮局部鼠标巡视均未发现目标可提前拾取。检测不点击、不追怪、不改变站位；读取通用敌人血条，不依赖英文名称。
- 保留230/227两点拾取、原空地开门、快捷键5回城及A3传送点中转回A5；维护、购物、维修和复活只在A5。
- `[cn] council_first_cast_s=5`、`council_second_cast_max_s=5`控制施法，缺项默认5/5；`atk_len_trav`不再控制CN新星K3C。检测/移动耗时另计，KP与8F输入方法不改。

**局部检测可能漏掉遮挡、范围外或未被鼠标覆盖的活怪，不等于确认议会全部死亡。第二点上限是累计施法时间，不是整个流程时限；整轮30秒未验收。**

## 保留功能

- GUI勾选KP、K3C或两者；使用线上当前选中角色。组合：A5→K3C→A5→KP→保存退出。
- 既有中文拾取白名单：所有符文、两件暗金基底（狂战斧/权冠）、完全恢复药水、无暇宝石及金币；品质和容量等检查保留。
- 优先拾取符文与两件暗金；金币等低价值物品尽量拾取，不保证无遗漏。出厂金币门槛9000，可在`[cn] min_gold_pickup`调整。
- 背包最右两列固定保护；GUI可给其他常驻物品加锁。维护非锁格直接Ctrl+左键转存。
- 每20局维护；失败局也计数，默认连续3局失败才停。共享栏默认全部存金币，不再编辑金额或反复核账。
- 生命/法力、佣兵、死亡恢复、穿戴、锁格保护及运行日志/拾取记录。

## 开发者：源码运行

此仓库保持双目录结构，`botty-cn/src`是当前GUI/游戏运行器；根目录`src/d2rbot`是其依赖的中文识别与保护代码，不要只下载其中一部分。

需要Windows x64、Python 3.10 x64和可用的Tesseract CLI（安装版无需这些准备）。在仓库根目录PowerShell执行：

```powershell
py -3.10 -m venv botty-cn\.venv
.\botty-cn\.venv\Scripts\python.exe -m pip install -r botty-cn\requirements-cn.lock.txt
Copy-Item botty-cn\config\custom.example.ini botty-cn\config\custom.ini
Copy-Item profiles\default profiles\local -Recurse
.\botty-cn\start-gui.ps1
```

只在首次初始化时复制默认配置；不要覆盖已有配置、锁格或恢复状态。把`[general] d2r_path`改为本机游戏目录，核对实际游戏设置目录。

校准默认资料是特定中文720p外观的起点，不是所有机器的通用认证。快捷键、画质、物品显示或语言变化后可能需要重新校准。

- `profiles/default`：公开默认校准资源、出厂空附加锁格及KP默认线路；首次复制到未跟踪的`profiles/local`。
- `botty-cn/config/custom.example.ini`：便携化示例，不含开发机保存路径或消息密钥。
- `runtime/ocr/tessdata`：中文/英文OCR模型资源；其他runtime历史不发布。
- `.venv`、`.env`、真实custom.ini、日志、掉落历史、恢复状态、个人锁格及备份不提交。

## 重新构建安装包

准备上述源码环境，以及Inno Setup和Tesseract CLI。在仓库根目录：

```powershell
.\botty-cn\.venv\Scripts\python.exe -m pip install -r packaging\windows\requirements-build.txt
.\packaging\windows\build.ps1 -ISCC 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

默认输出`dist/BottyCN-0.2.4-cn.20261202.1`。构建包含冻结依赖检查、说明、许可及SHA-256文件清单，不会自动开始游戏操作。

## 验证范围

构建时本次相关检查76项通过，并完成冻结程序OCR/依赖自检、1225张参照PNG完整性及9个关键冻结模块与源码一致性核对。**这些不是实机流程或长期运行验收。**

可运行本次相关检查（需要pytest、numpy、opencv等，不是整个历史测试集）：

```powershell
python -m pytest tests/test_cn_release_024.py tests/test_cn_council_combat.py tests/test_cn_council_perception.py tests/test_cn_council_loot.py tests/test_cn_trav_portal_spot.py -q
```

两项历史现场回放依赖开发机私有截图，公开源码缺少时会明确跳过，不把跳过当作通过。新残怪血条fixture只保留顶部HUD，不含整张私人游戏截图。

## 来源与许可

基于[johannes-do/botty](https://github.com/johannes-do/botty)适配，保留上游许可。源码许可见[LICENSE.txt](LICENSE.txt)；第三方依赖和模型遵守各自许可，安装包包含依赖许可清单。

未接入的旧优化示例文件存在不代表相应功能已启用或验收。
