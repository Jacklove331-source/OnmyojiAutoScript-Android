import 'package:flutter/services.dart';

/// 调用 Android 系统设置、安装器和 Shizuku 授权的原生入口。
class OasSystem {
  OasSystem._();

  static const MethodChannel _channel = MethodChannel('oasx/system');

  /// page: accessibility / notification / app_detail / shizuku
  static Future<bool> open(String page) async {
    try {
      final bool? ok = await _channel.invokeMethod<bool>(
        'open',
        <String, String>{'page': page},
      );
      return ok ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  /// 服务在线时直接申请权限，离线时引导用户在管理器启动服务。
  static Future<String?> requestShizukuPermission() async {
    try {
      final String? status =
          await _channel.invokeMethod<String>('requestShizukuPermission');
      return switch (status) {
        'granted' => 'Shizuku 已授权',
        'denied' => '未授予 Shizuku 权限，可再次点按申请',
        'unsupported' => '请将 Shizuku 更新至 v11 或以上版本',
        'blocked' => await open('shizuku')
            ? '请在 Shizuku 的应用管理中授权 OASX Mobile'
            : '请手动打开 Shizuku，在应用管理中授权 OASX Mobile',
        'unavailable' => await open('shizuku')
            ? null
            : '请安装并启动 Shizuku，然后返回授权',
        'pending' => null,
        _ => '申请 Shizuku 权限失败，请稍后重试',
      };
    } on PlatformException {
      return '申请 Shizuku 权限失败，请稍后重试';
    } on MissingPluginException {
      return '申请 Shizuku 权限失败，请稍后重试';
    }
  }

  /// 调用系统安装器安装本地已下载校验通过的 APK（首次若缺未知来源权限会跳系统授权页）。
  static Future<bool> installApk(String path) async {
    try {
      final bool? ok = await _channel.invokeMethod<bool>(
        'installApk',
        <String, String>{'path': path},
      );
      return ok ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }
}
