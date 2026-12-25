# Android 工程

`buildozer.spec` 固定包名、双架构、WebView bootstrap 与资源规则。`build_src/` 由项目脚本生成，构建产物位于 `bin/`。

请在 Linux 或 WSL 内执行。

```sh
bash scripts/build_android.sh
```

需要公司联调配置时执行 `bash scripts/build_android.sh --include-protocol-config`。构建依赖、私有配置、原签名迁移及已验证范围见 [完整开发说明](../DEVELOPMENT.md)。
