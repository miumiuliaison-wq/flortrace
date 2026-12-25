# 云运动 3.6.7 接口清单

路径来自新版 `com.yunzhi.tiyu.http.API` 的 Retrofit 注解；函数名不等于 URL。

| 客户端方法 | 路径 | 说明 |
|---|---|---|
| `school_list` | `app/lisshtcool` | 登录前目录，签名明文请求 |
| `select_school` | 本地选择 | 学校 ID、完整名称精确匹配唯一学校，并切换服务 |
| `login` | `login/appLoginHGD` | 学校 100 专用；106 使用 appLoginCHZU，其余默认 appLogin；保留显式覆盖 |
| `running_task` | `run/getHomeRunInfo` | 任务在 cralist，周目标等信息也可能位于根对象 |
| `today_data` | `run/myInfoCrsRunInfo` | 今日数据 |
| `record_list` | `run/crsReocordInfoList` | 记录列表 |
| `start_run` | `run/start` | 本地模拟服务验收 |
| `send_points` | `run/splitPointCheating` | 当前跑步页面调用；gzip 后加密，本地模拟验收 |
| `finish_run` | `run/finish` | 本地模拟服务验收 |

## 学校与登录

目录返回 `schoolName`、`schoolId`、`schoolUrl` 等字段。先精确选校，再对学校服务登录。登录字段为 `userName`、`password`、`schoolId`、`type`。合肥工业大学在线目录确认学校 ID 为 `100`。

`probe` 只调用目录、登录和三项查询；没有凭据时仍可查询学校。业务失败不会覆盖为成功目录。`login.json` 只保存学校、服务地址和认证是否成功，不保存令牌。

## 跑步报文与本地验收

- 开始字段为 `raId`、`raRunArea`、`raType`、`isMorning`；返回 ID 关联后续 `crsRunRecordId`。
- 内部轨迹保留毫秒、公里；上传按新版 UpPointModel 转为累计秒、米和步数，模拟标记字段为 isRunMock（字符串）。
- 段统计为末点减首点；mileage 米、times 秒、StepNumber 大写 S、speeds 分钟/公里、runSteps 步/分钟、strides 米/步。
- 起点累计量为零，连续分段共享边界点，各段里程、时间和步数之和与最终汇总一致。实时模式等到本段末点累计时间后再上传。
- 结束按当前页面 S1 构造：id 为开跑记录、raId 为任务，recordStartTime 原样取服务端；recordMileage 公里、duration 秒、recodeCadence 步/分钟、recodePace 分钟/公里，带设备与任务字段。
- canSport=N 或没有服务端开始时间时不上传；上传或结束失败不计次。自动任务失败会持久关闭，不按十分钟循环重建记录。

3.6.7 同时保留 runSendPoint → run/splitPoints 和 runNewSendPoint → run/splitPointCheating 注解。当前 SportRunMapActivity 的 newSendPoint、sendLastPoints 调用后者；旧路径不能因为还存在于接口表就视作当前有效。依据与局限见 [2.0.3 修复记录](verification-2.0.3.md)。

写入流程此次只在本地模拟服务验证，没有在线创建记录，也没有证明平台会将生成数据判为有效运动。

## 默认调度

周一到周日均可运行，每周上限 7 次；自动与手动共用客户端同日去重和并发保护。计数按 ISO 周保存，跨周不删除旧记录。自定义周上限仍可在设置中修改。
