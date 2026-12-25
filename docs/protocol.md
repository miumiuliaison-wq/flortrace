# 云运动 3.6.7 传输协议

依据：`qqdownloadbase(4).apk`，包名 `com.yunzhi.tiyu`，版本 3.6.7 / 65。
SHA-256：`99f9438e7844cdb1d6863e3b5c120e46d2a4da863b7ec237ca283cc4a13dba81`。

## 请求

公共入口为 `https://sports.aiyyd.com:9011/api/`。选校后使用学校目录的 `schoolUrl` 登录；登录返回的学校信息可再次更新服务地址。

请求头包含 `isApp`、`deviceId`、`deviceName`、`version`、`sysVersion`、`platform`、`uuid`、`utc`、`sign`。业务请求另带 `token`。版本和系统版本取自本机配置。

签名为 `md5("platform=android&utc=<秒>&uuid=<大写UUID4>&appsecret=<应用侧常量>")`，签名中的 UUID 必须与请求头相同。

普通业务 JSON 使用 SM4-ECB、单层 PKCS7 填充，输出 Base64 `content`。随机 16 字节 SM4 密钥先 Base64，再用服务端 SM2 公钥封装为 `04||C1||C3||C2`，整体 Base64 后放入 `cipherKey`。请求密钥留在本次调用内存中，用于解析响应。

| 接口 | 请求处理 |
|---|---|
| `app/lisshtcool` | 签名明文 JSON，不套信封、不带 token |
| 普通业务请求 | SM4/SM2 信封 |
| `run/splitPointCheating`、`run/splitPointBreakpoint`、`aiSport/student/taskImgUpload` | 先 gzip，再加密 |
| `dfs/uploadPub` | 原版为不套信封的上传分支；此次不验收文件上传 |

## 响应

`RetrofitService$a.intercept` 表明：明文 JSON 对象直接解析，其余响应使用当前 SM4 密钥解密；`run/crsReocordInfo` 解密后还需解 gzip。

客户端兼容裸 Base64 和 JSON 字符串包裹的 Base64。合肥工大登录线上观察到后一种形式。解码后应为 `{code:200,data:...}`；HTTP、业务、解密失败及非对象响应均不能当作成功。

`call_raw` 返回解码后的完整响应；`call` 校验成功码并返回 `data`。登录额外要求非空 token，不将完整 token 写入日志或报告。

## 证据与来源

- 两种架构的 `libcrs-sdk.so` 与 3.6.2 对应文件的 SHA-256 相同，此次复用应用侧常量。
- 静态依据：`API` Retrofit 注解、`JTRetrofitService$a.intercept`、`RetrofitService$a.intercept`、`SelectSchoolActivity.o`、`LoginActivity.o`、`LoginPresenter.toLoginHGD`。
- SM4 固定向量使用标准首块 `681edf34d206965e86b3e94f536e42460`；含单层填充的完整密文另经 OpenSSL 独立计算，不以自身往返作为唯一证据。
- 分析工具：[Androguard](https://github.com/androguard/androguard)、[JADX](https://github.com/skylot/jadx)。运行时复用现有随包算法，没有增加安卓依赖。
- 覆盖范围见 [验收记录](verification-2.0.1.md)。

## 2.0.3 活动调用链修正

不能仅凭 API 中残留的旧注解确定上传入口。SportRunMapActivity.newSendPoint 与 sendLastPoints 均调用 runNewSendPoint，对应 run/splitPointCheating；拦截器对其 gzip 后加密。

SportRunMapActivity.b2 构造当前段统计，UpPointsModel 的实际 Gson 字段为 StepNumber（大写 S）；W2 与 b2 的调用链表明上传里程为米、时间为秒。客户端只在上行边界转换单位，不更改内部时间节流与公里计数。结束字段依据 S1 字节码校正。详见 [2.0.3 静态证据和验收](verification-2.0.3.md)。
