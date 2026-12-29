# UCAS SEP 实用工具包 (`ucas-sep-toolkit`)

面向中国科学院大学（UCAS）SEP 生态（SEP 主平台 / 教务系统 `jwxk` / 网络教学平台 `mooc`）的**护眼极简桌面效率工具箱**，采用可扩展模块化框架设计，方便逐步叠加各类自动化与批处理小工具，减少校园系统中的重复劳动。

---

## 核心设计特点

1. **护眼极简桌面界面（Python `tkinter` + 零额外 GUI 依赖）**
   - 内置 10 套护眼主题：5 套浅色纸面（**暖米白**、**豆沙绿**、**雾霭蓝**、**藕荷粉**、**烟霞紫**）+ 5 套桌面深色（**暖炭黑**、**极夜纯黑**、**星夜曜石**、**墨松深绿**、**暮夜靛蓝**），左下角色点或设置页一键实时切换并记忆。
   - 左侧极简导航栏 + 右侧留白卡片工作区 + 底部可折叠运行日志与进度条，视觉清爽不杂乱。
   - 开启 Windows HiDPI 感知，高分屏下字体与 1px 细线清晰锐利。

2. **统一持久化 Edge 会话与安全机制**
   - 复用 Windows 自带 Microsoft Edge（`channel="msedge"`），登录态保存在独立的 `data/edge_profile/`，**绝不保存明文密码**，也不干扰系统日常浏览器。
   - 平时后台静默执行；首次使用或会话过期时自动弹出 Edge 窗口由你手动完成登录，登录一次即可被所有工具共享。

3. **模块化工具扩展架构**
   - 所有具体功能均以独立工具模块存放于 `app/tools/`，继承 `BaseTool` 并在 `app/tools/registry.py` 注册后，即可自动接入左侧导航栏、工作台卡片、全局主题切换、后台任务队列（防并发冲突 + 随时取消）以及统一导出目录。

---

## 目录结构

```text
ucas-sep-toolkit/
├── main.py                  # 命令行启动入口
├── run.pyw                  # 无黑窗 GUI 启动入口
├── start.bat                # Windows 双击快捷启动
├── requirements.txt         # 依赖清单（仅 playwright）
├── data/                    # 运行期数据（自动生成）
│   ├── edge_profile/        # 独立 Edge 登录会话目录
│   ├── exports/             # 工具默认导出目录
│   └── settings.json        # 主题、窗口与工具偏好设置
├── app/
│   ├── config.py            # 全局常量与 SEP/jwxk/mooc 入口 URL
│   ├── storage.py           # JSON 配置持久化
│   ├── theme.py             # 4 套护眼低饱和配色与字体体系
│   ├── core/
│   │   ├── session.py           # Playwright + Edge 会话与 SEP 三站 SSO 客户端
│   │   ├── runner.py            # 后台单并发任务执行器与事件队列
│   │   ├── eval_rules.py        # 本科期末评教智能规则引擎
│   │   ├── course_eval_driver.py# 本科期末评教 (bkkcpj) Playwright 驱动
│   │   ├── lecture_models.py    # 讲座数据模型、专题/关键词筛选、增量缓存与 ICS 导出
│   │   ├── jwxk_http.py         # jwxk 纯 HTTP 极速通道与 HTML 解析器
│   │   ├── schedule.py          # 本学期课表解析与讲座时间软冲突检测
│   │   └── lecture_driver.py    # 双引擎（HTTP 快通道 + Edge 兜底）讲座与课表驱动
│   ├── ui/
│   │   ├── widgets.py           # 卡片、扁平按钮、状态胶囊、滚动容器、日志抽屉
│   │   └── main_window.py       # 主窗口框架
│   └── tools/
│       ├── base.py              # BaseTool / ToolPanel / ToolContext 扩展接口
│       ├── registry.py          # 工具注册表
│       ├── overview.py          # 工作台概览页
│       ├── course_eval.py       # 实用工具：本科期末评教一键自动填充
│       ├── lecture_assistant.py # 实用工具：讲座专题筛选、单次预约与到点自动预约
│       ├── portal_launcher.py   # 基础工具：三站 SSO 诊断与免密快开
│       └── settings_view.py     # 偏好设置页
└── tests/
    └── test_framework.py    # 核心框架与 GUI 冒烟测试
```

---

## 启动方式

- **推荐**：直接双击 [`start.bat`](./start.bat) 或 [`run.pyw`](./run.pyw)（无控制台黑窗）。
- 或在终端运行：
  ```powershell
  python main.py
  ```

---

## 后续新增工具的方式

1. 在 `app/tools/` 下新建工具模块（例如 `app/tools/course_eval.py`），实现 `BaseTool` 与对应的 `ToolPanel`。
2. 在 `app/tools/registry.py` 的 `build_default_registry()` 中调用 `registry.register(YourTool())`。
3. 工具内通过 `self.ctx.run_task(...)` 与 `self.ctx.create_sep_client(...)` 即可直接复用登录态、进度条、取消按钮与运行日志。
