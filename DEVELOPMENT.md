# 换电脑继续开发

仓库根目录现已包含 flortrace 2.4.0 的完整开发工程。`src/bumo/` 是 Python 核心与应用资源，`android/` 和 `scripts/` 提供 WebView 后台保活外壳补丁与构建入口，`.github/workflows/build-android.yml` 提供云端双架构 APK 自动打包与 Release 发布，`tests/` 提供本地测试。原来的 `source/` 仍可单独运行地图组件。

当前源码为 2.4.0，已包含 Android 后台保活前台服务、时间段随机自动定时跑步及手机端界面优化。

## 下载工程

推荐用 Git，以便之后拉取更新。

```sh
git clone https://github.com/miumiuliaison-wq/flortrace.git
cd flortrace
```

也可在仓库首页选择 Code → Download ZIP。请下载 `main` 分支的完整工程。历史 Release 自动生成的 Source code 压缩包对应历史标签，旧标签可能早于完整源码上传。

## Windows 或 Linux 开发环境

安装 Python 3.10 或更高版本。Windows 安装器需包含 Tcl/Tk，Linux 的桌面窗口通常需要额外安装 `python3-tk`。

```sh
python -m venv .venv
```

Windows PowerShell 激活环境。

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
python flortrace.pyw
```

如果 PowerShell 限制激活脚本，可以直接使用 `.\.venv\Scripts\python.exe` 执行后续命令。Linux 使用 `source .venv/bin/activate` 激活。

在浏览器中打开完整界面与地图。

```sh
python -m bumo.cli --home .local-data map
```

该命令只启动本机服务和界面。账号、路线、收藏和历史写入指定数据目录，页面打开后由用户明确操作业务功能。

## 公司服务联调配置

请求签名密钥从本机私有配置读取。复制 `protocol.example.json` 为仓库根目录的 `protocol.local.json`，填写公司提供的 `app_secret`。此文件已加入 Git 忽略规则。

可改用环境变量 `FLORTRACE_APP_SECRET`，或用 `FLORTRACE_PROTOCOL_CONFIG` 指向另一份私有 JSON 文件。缺少密钥时可以打开本地界面，发送需要签名的请求时会提示配置缺失。账号密码继续通过应用设置填写。

迁移到新电脑时，请通过可信的私密途径单独带上联调配置。不要把 `protocol.local.json`、账号配置、日志或设备数据提交到仓库。

## Android 构建

Android 使用 python-for-android 的 WebView bootstrap。请在 Linux 或 WSL Ubuntu 24.04 内构建，并把仓库放在 Linux 文件系统目录，以减少跨文件系统构建问题。

Ubuntu 依赖参考官方工具要求。

```sh
sudo apt update
sudo apt install -y build-essential git zip unzip openjdk-17-jdk-headless \
  libffi-dev libssl-dev zlib1g-dev autoconf libtool automake libltdl-dev \
  pkg-config cmake libncurses-dev python3-dev python3-venv python3-pip
python3 -m venv .venv-android
source .venv-android/bin/activate
python -m pip install -r requirements-android.txt
bash scripts/build_android.sh
```

默认生成包含界面和离线功能的 APK。公司联调 APK 需要明确把本机私有配置加入构建。

```sh
bash scripts/build_android.sh --include-protocol-config
```

加入的客户端请求密钥会存在生成的 APK 中，请按公司分发范围管理该 APK。该操作只在被 Git 忽略的构建目录写入配置。

首次构建需要联网下载 Android SDK、NDK 和原生依赖。SDK API 33、NDK r28c、双架构和包名沿用工程设置。构建脚本固定 python-for-android 上游提交 `8aba7685beea080d0e34375e6c0e2067a2dcad0a`，再应用项目内外壳补丁。

构建缓存默认是 `~/.cache/flortrace-android`，可用 `BUMO_WSL_DIR` 修改，产物收集到仓库的 `android/bin/`。`P4A_SOURCE` 可指定相同提交的已有上游检出。

当前电脑的旧 WSL 构建环境已不可用。本次验证了源码、打包准备和外壳模板补丁，没有重新编译完整 Android APK。SDK 下载、原生编译及真机安装需在新电脑验证。

## 覆盖升级与签名

新电脑默认生成自己的 debug 签名。要覆盖安装原 APK，必须通过私密方式迁移原构建所用的签名文件并核对证书摘要。签名私钥和密码不放入 GitHub。原包名是 `com.local.bumo`。

## 轻量本地检查

只运行所修改模块的相关检查。下面的测试使用虚构密钥，不会验证线上账号。

```powershell
$env:PYTHONPATH = 'src;tests'
$env:FLORTRACE_APP_SECRET = 'flortrace-offline-fixture-only'
python -m unittest test_protocol_config test_crypto test_client test_packaging -q
```

Linux 中使用 `PYTHONPATH=src:tests FLORTRACE_APP_SECRET=flortrace-offline-fixture-only python -m unittest ...`。浏览器验收脚本是可选开发工具，依赖 Node.js、Playwright 与 Chromium。图标再生脚本需要 Pillow，已经提供的图标可直接用于构建。

第三方库、字体和素材按原有许可及说明提供。[第三方说明](THIRD_PARTY.md)

构建方式依据 [python-for-android 官方指南](https://python-for-android.readthedocs.io/en/latest/quickstart.html)。
