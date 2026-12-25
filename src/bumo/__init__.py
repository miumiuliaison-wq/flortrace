# -*- coding: utf-8 -*-
"""bumo —— flortrace

校园跑步打卡客户端：协议层、数据生成、调度、桌面面板与安卓外壳。

包内模块分工
------------
config      配置模型与读写（唯一的默认值来源）
crypto      传输编解码：SM4 报文加密、SM2 密钥封装、请求签名
client      业务客户端：登录、任务、开跑、传点、结束
track       轨迹与分段统计生成
engine      引擎：串起协议与数据，产出一次完整记录
scheduler   每周频次调度
server      安卓端本地 HTTP 服务（WebView 外壳用）
gui         桌面面板（tkinter）
cli         命令行入口
"""

__version__ = "2.3.8"
APP_NAME = "flortrace"
