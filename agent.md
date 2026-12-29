# Agent 开发规范 (`ucas-sep-toolkit`)

本文件为 **UCAS SEP 工具箱** 的工程协作与开发准则，后续新对话或迭代均应优先遵循。

---

## 1. 版本管理与文档更新纪律（必守）

- **禁止自主管理 GitHub**：Agent **不得**主动执行 `git push`、创建/修改远端仓库或自主发起 GitHub 同步；是否提交及何时推送到 GitHub，**完全由用户自行判断并在累计修改后明确指示**。
- **`README.md` 更新时机**：**仅在用户指示推送到 GitHub 时**才同步更新 `README.md`，日常开发与局部改动无需频繁修改 `README.md`。
- **`progress.md` 更新约定**：每次完成功能开发或问题修复后，在 `progress.md` 追加简明记录；**单次更新不要太长**（控制在 3–5 行以内，只写关键变化与验证结果）。
- **隐私安全红线**：`data/`（含 `edge_profile/`、`cookies_snapshot.json`、`settings.json`、`lectures_state.json`、`schedule_cache.json`、`exports/`）严禁纳入 Git，代码中绝不保存任何明文账号密码。

---

## 2. 产品边界与设计原则

- **定位**：面向 UCAS SEP 生态（`sep.ucas.ac.cn` / `jwxk.ucas.ac.cn` / `bkkcpj.ucas.ac.cn` / `mooc.ucas.edu.cn`）的**个人效率工具箱**，只做减少个人重复劳动的非竞争性辅助。
- **合规底线**：不绕过任何验证码/反爬机制、不做高频并发刷接口、不损害他人公平利益。
- **软规则优先**：类似“课表冲突检测”等辅助判断应采用软提示或可选隐藏，**不得硬性禁用用户的合法操作**，避免误判卡死流程。

---

## 3. 架构与编码规范

- **模块化扩展**：
  - `app/core/`：纯逻辑规则、数据模型、HTTP 快通道与 Playwright 驱动（纯逻辑与浏览器操作分离，便于单测）。
  - `app/tools/`：每个工具继承 `BaseTool` 与 `ToolPanel`，在 `app/tools/registry.py` 注册即可挂载。
  - `app/ui/`：主窗口与主题感知公共控件。
- **双引擎拉取策略**：
  - `jwxk` 等服务端渲染 HTML 页面优先走 `app/core/jwxk_http.py`（复用 `data/cookies_snapshot.json` + 增量早停 + 本地缓存），多线程并发必须通过 `http_client.clone()` 隔离 `requests.Session` 且按 `(domain, path, name)` 保留 Cookie。
  - 仅在会话过期、复杂 SPA（如 `bkkcpj`）或需用户可视确认的操作时回退至 Playwright + 系统 Microsoft Edge（`channel="msedge"`）。
- **Playwright `sync_api` 避坑**：
  - 浏览器等待循环中必须使用 `session.pump_events(...)`（内部 `wait_for_timeout`），禁止仅用 `time.sleep()` 轮询缓存属性 `page.url`；判定 SEP 登录态时通过 `page.evaluate("() => window.location.href")` 读取实时地址。

---

## 4. GUI 与视觉规范

- **桌面低亮度护眼极简风格**：全部 10 套主题（5 浅色柔光纸面 + 5 桌面深色）统一定义在 `app/theme.py`，适配电脑大屏低眩光观看；新增控件必须实现 `apply_theme(palette)`。
- **极简信息呈现**：
  - 禁止堆砌冗长说明文字，**严禁将讨论期的内部代号（如“方案 A/B”）暴露到界面中**。
  - 表格为核心的工具设置 `fill_viewport = True` 让主列表撑满视口高度；启动窗口保持居中且占屏幕面积 1/2。

---

## 5. 改动自检标准

每次修改代码后，交付前必须执行并确认通过：
1. 语法编译检查：`python -m compileall -q app tests`
2. 单元测试与 GUI 冒烟测试：`python -m unittest discover -s tests -v`
3. 兼容性核对：新增缓存/配置字段必须向后兼容已有的本地 `data/*.json` 文件，不得因旧字段缺失报错。
