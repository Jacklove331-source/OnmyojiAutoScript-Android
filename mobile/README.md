# OASX Mobile（Android 手机端独立托管版）

本目录为 **OASX Mobile（Android 手机端）** 源码工程，基于 Flutter + Chaquopy 内嵌 Python 3.10 + Shizuku 免 Root 后台虚拟屏运行。

完整功能介绍、实机效果截图、APK 下载与编译说明请查看仓库根目录说明文档：[../README.md](../README.md)。

## 本地构建 APK

```powershell
flutter pub get
flutter build apk --release --no-tree-shake-icons --target-platform android-arm64
```

## 开源协议

本目录遵循 [GNU General Public License v3.0](LICENSE)。
