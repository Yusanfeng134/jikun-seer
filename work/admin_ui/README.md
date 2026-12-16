# 鸡坤PVP助手 · Square UI 管理后台

基于 **Square UI** 官方模板 `templates/dashboard-5`（Next.js 16 + shadcn/ui + Tailwind CSS 4）改造，
数据由原 Python 管理后台（`admin_server.py`）通过只读 JSON API 提供。

## 运行地址

| 服务 | 地址 | 说明 |
|---|---|---|
| **新版 Square UI** | http://127.0.0.1:3300 | 本工程（Next.js 生产模式） |
| 旧版后台 / API | http://127.0.0.1:8765 | Python，提供 JSON API 与未迁移页面 |
| 旧版入口跳转 | http://127.0.0.1:8765/square | 302 → 3300 |

## 技术栈

- Next.js 16.2.6（App Router，`next start` 生产服务）
- shadcn/ui（Radix UI）+ Tailwind CSS 4
- 模板来源：https://github.com/ln-dev7/square-ui （dashboard-5）
- 数据源：Python 后台 `/api/admin/*`（只读 JSON）

## 已迁移页面

- `/` 概览：统计卡片、每日对局/胜率图、账号对局、最近对局、版本分布
- `/accounts` 账号：UID/版本/状态筛选、排序、分页
- `/accounts/[uid]` 账号详情：对局/异常/推广绑定
- `/metrics` 数据指标：统计、图表、版本分布、每日明细
- `/dist` 分销：推广者账号绑定、邀请/有效/活跃/奖励

侧栏中带 ↗ 的页面（测试看板、批次、日志、反馈、异常、错误、知识库、AI 决策、风控、版本对比、发布管理）
暂未迁移，直接跳旧版 Python 后台对应页面。

## 开发 / 构建

```powershell
cd E:\seer研究室\work\admin_ui
npm install
npm run dev        # 开发：http://127.0.0.1:3000

npm run build
node node_modules\next\dist\bin\next start -p 3300   # 生产
```

生产服务由 `admin_watchdog.py` 守护（与 Python 后台一起，掉线自动拉起）。

## Python API（只读）

在 `admin_server.py` 中实现：

- `GET /api/admin/overview`：统计、每日趋势、版本分布、最近对局、告警
- `GET /api/admin/accounts?uid=&ver=&status=&sort=&order=&page=&per_page=`
- `GET /api/admin/account?uid=`
- `GET /api/admin/dist`

数据保存在旧后台的 `admin_cache/parsed.json`，Square UI 只读展示；
写操作（标签、批量标签、发布、结算等）暂时走旧版页面。

## 目录

```
admin_ui/
├─ app/                     # 页面（概览/账号/数据指标/分销）
├─ components/dashboard/    # 业务组件（侧栏/顶栏/图表/表格）
├─ components/ui/           # shadcn/ui 组件
├─ lib/admin-api.ts         # Python API 客户端与类型
└─ README.md
```
