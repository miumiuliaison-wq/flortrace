# 架构与数据流

## 1. 分层

```
            ┌──────────────────────────────────────────────┐
  外壳层     │ gui.py（Windows tkinter）  server.py（安卓）   │
            └───────────────┬──────────────────────────────┘
                            │ 调用
            ┌───────────────▼──────────────────────────────┐
  编排层     │ scheduler.py（该不该跑）  engine.py（怎么跑）  │
            └───────────────┬──────────────────────────────┘
                            │ 组装
            ┌───────────────▼──────────────────────────────┐
  能力层     │ client.py（业务请求）  track.py（轨迹/统计）    │
            └───────────────┬──────────────────────────────┘
                            │ 编码
            ┌───────────────▼──────────────────────────────┐
  传输层     │ crypto.py（SM4 信封 / SM2 封装 / md5 签名）    │
            └──────────────────────────────────────────────┘
```

分层的硬约束：

- `crypto` 不认识业务，只处理字节；
- `client` 不认识界面，只发请求；
- `scheduler` 是纯函数式决策，**不 sleep、不起线程**，跑不跑由外壳驱动；
- 外壳只负责渲染与把按钮映射成调用。

这样同一份 `engine + scheduler` 可以同时驱动桌面和手机，也让调度逻辑可单测。

## 2. 一次打卡的时序

```
scheduler.tick()
  ├─ 前置判断（凭据/周额/今天/周末/时间窗）──不满足直接返回状态
  └─ engine.run_once()
        ├─ routes.load_route()            校验学校绑定、WGS84 闭合与用户确认，失败不登录或开跑
        ├─ client.login()                 拿 token（并可能切换 base_url）
        ├─ client.running_task()          取任务；失败则用配置里的 task 段
        ├─ client.start_run()             拿 crsRunRecordId
        ├─ track.generate_route_track()   沿已保存路线跑圈，保留每个转弯
        ├─ 分批 client.send_points()      每批 ≤ chunk 个点（默认 30）
        │    └─ realtime=True 时按点时间轴 sleep，模拟真实上传节奏
        ├─ client.finish_run()            id/raId/recordStartTime/recordMileage/duration…
        └─ engine.mark_done()             写入本周计数（state.json）
```

关键点：

- **任务来源双通道**：优先服务端任务（含单次里程区间、步频区间），拿不到时回落到
  配置里的 `task.ra_id / ra_type / ra_run_area`，因此离线排障也能跑。
- **统计口径**：分段汇总统一用「末点 − 首点」，与客户端统计一致；
  整段汇总用 `track.generate_route_track` 的返回值。
- **时间轴**：`runTime` 是相对开跑的毫秒；`realtime` 只影响两次上传之间的等待，
  不改变报文内容。

## 3. 状态与落盘

数据目录（桌面默认项目根，安卓为 ANDROID_PRIVATE，即应用私有 `files/`）：

| 文件 | 内容 | 谁写 |
|---|---|---|
| `config.json` | 账号、目标区间、任务固定值 | 设置页 / CLI |
| `state.json` | `weeks: {"2026-W43": [{date,time,record,km}]}`，以及 `auto_enabled` | engine |
| `route.json` | 当前学校确认的 WGS84 闭合 GeoJSON 折线；显式清空时为 null | 地图接口 |
| `map-search-cache.json` | 公开地点查询缓存，七天过期、最多 100 项 | 地图搜索 |
| `daka.log` | 追加式运行日志 | engine / runtime |
| `.disclaimer` | 免责确认时间戳（秒） | 外壳 |
| `schools.json` | 探测时抓到的学校列表原文 | engine.probe |
| `import_error.log` | 仅在引擎导入失败时出现 | server 兜底 |

`state.json` 以 ISO 周为键，跨周自动开新桶，不需要清理。

## 4. 两个外壳的差异

| | 桌面 `gui.py` | 安卓 `server.py` |
|---|---|---|
| 交互 | tkinter 控件 | WebView 里的 HTML/CSS/JS |
| 自动模式 | `root.after` 定时器 | 守护线程 + `Event` 停止位 |
| 配置 | tkinter 表单 | `/api/config` + 表单扁平化（`config.apply_form`） |
| 日志 | Text 控件 | 内存环形缓冲 + `/api/log` 轮询 |
| 端口 | — | 127.0.0.1:5000（另监听 8000/8080 兜底） |

## 5. 失败处理策略

- **配置缺失**：`engine.ready()` 提前拦截，只写一条提示日志，不发请求；
- **任务接口异常**：降级到配置里的任务；
- **网络异常**：向上抛，由外壳写日志（不自动重试，避免叠加脏数据）；
- **引擎导入失败**（安卓）：`server` 仍启动，用错误页把 traceback 显示在屏幕上，
  而不是让进程退出——这条是 1.x 阶段踩过的坑，见 `CHANGELOG.md`。

## 6. 可扩展点

| 需求 | 改动位置 |
|---|---|
| 换场地形状（非环形） | `track.stadium_loop` 换实现，保持返回闭合点列 |
| 支持新任务类型 | `engine.normalize_task` 增加字段映射 |
| 换外壳（如 CLI 守护） | 复用 `scheduler.tick()`，自己加定时器 |
| 界面改版 | 只动 `assets/web/*`，不用重编 C 层 |
