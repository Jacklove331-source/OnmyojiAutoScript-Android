package com.oas.oasx

import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.provider.OpenableColumns
import java.io.ByteArrayOutputStream
import android.util.Log
import androidx.core.content.FileProvider
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import rikka.shizuku.Shizuku
import java.io.File

/**
 * OASX Mobile 入口。
 *
 * 启动顺序：
 * 1. 初始化 Chaquopy（嵌入 CPython）；
 * 2. 在本进程内起 Python 的本地 HTTP 服务（默认 127.0.0.1:22267），供 Flutter 界面连接；
 * 3. Flutter 端照旧通过 `ApiClient.address` 指向 127.0.0.1 即可复用 OASX 全部界面。
 */
class MainActivity : FlutterActivity() {

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        // 权限引导与标准 APK 安装器调用
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "oasx/system")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "open" -> {
                        val page = call.argument<String>("page") ?: ""
                        result.success(openSystemPage(page))
                    }
                    "pickConfig" -> pickConfig(result)
                    "requestShizukuPermission" -> requestShizukuPermission(result)
                    "installApk" -> {
                        val path = call.argument<String>("path") ?: ""
                        result.success(installApk(path))
                    }
                    else -> result.notImplemented()
                }
            }
    }

    private var pendingShizuku: MethodChannel.Result? = null
    private val shizukuPermissionListener = Shizuku.OnRequestPermissionResultListener { code, grant ->
        if (code == SHIZUKU_REQUEST_CODE) {
            runOnUiThread {
                finishShizukuRequest(if (grant == PackageManager.PERMISSION_GRANTED) "granted" else "denied")
            }
        }
    }
    private val shizukuDeathListener = Shizuku.OnBinderDeadListener {
        runOnUiThread { finishShizukuRequest("unavailable") }
    }

    private fun requestShizukuPermission(result: MethodChannel.Result) {
        if (pendingShizuku != null) {
            result.success("pending")
            return
        }
        try {
            when {
                !Shizuku.pingBinder() -> result.success("unavailable")
                Shizuku.isPreV11() -> result.success("unsupported")
                Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED -> result.success("granted")
                Shizuku.shouldShowRequestPermissionRationale() -> result.success("blocked")
                else -> {
                    pendingShizuku = result
                    Shizuku.addRequestPermissionResultListener(shizukuPermissionListener)
                    Shizuku.addBinderDeadListener(shizukuDeathListener)
                    Shizuku.requestPermission(SHIZUKU_REQUEST_CODE)
                }
            }
        } catch (_: Exception) {
            if (pendingShizuku === result) finishShizukuRequest("failed")
            else result.success("failed")
        }
    }

    private fun finishShizukuRequest(status: String) {
        val reply = pendingShizuku ?: return
        pendingShizuku = null
        Shizuku.removeRequestPermissionResultListener(shizukuPermissionListener)
        Shizuku.removeBinderDeadListener(shizukuDeathListener)
        reply.success(status)
    }

    private var pendingConfig: MethodChannel.Result? = null

    private class ConfigReadFailure(val code: String) : Exception()

    private fun pickConfig(result: MethodChannel.Result) {
        if (pendingConfig != null) {
            result.error("config_busy", "正在导入配置，请稍候", null)
            return
        }
        pendingConfig = result
        try {
            // Downloads 对 JSON 的 MIME 标记不统一，以实际显示名校验后缀。
            val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                addCategory(Intent.CATEGORY_OPENABLE)
                type = "*/*"
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivityForResult(intent, CONFIG_REQUEST_CODE)
        } catch (_: Exception) {
            pendingConfig = null
            result.error("config_read_failed", "读取配置文件失败，请重新选择", null)
        }
    }

    private fun readConfig(uri: Uri, reply: MethodChannel.Result) {
        try {
            // 查询元数据和分块读取均在后台执行，不信任提供方报告的文件大小。
            Thread({
                var value: Map<String, Any>? = null
                var failure: String? = null
                try {
                    val name = contentResolver.query(
                        uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null
                    )?.use { cursor ->
                        val column = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if (column >= 0 && cursor.moveToFirst()) cursor.getString(column) else null
                    } ?: throw ConfigReadFailure("config_read_failed")
                    if (!name.endsWith(".json", ignoreCase = true)) {
                        throw ConfigReadFailure("config_not_json")
                    }
                    val bytes = contentResolver.openInputStream(uri)?.use { input ->
                        ByteArrayOutputStream().use { output ->
                            val buffer = ByteArray(8192)
                            var total = 0
                            while (true) {
                                val count = input.read(buffer)
                                if (count < 0) break
                                if (count == 0) continue
                                if (count > CONFIG_MAX_BYTES - total) {
                                    throw ConfigReadFailure("config_too_large")
                                }
                                output.write(buffer, 0, count)
                                total += count
                            }
                            output.toByteArray()
                        }
                    } ?: throw ConfigReadFailure("config_read_failed")
                    value = mapOf("file_name" to name, "bytes" to bytes)
                } catch (error: ConfigReadFailure) {
                    failure = error.code
                } catch (_: Exception) {
                    failure = "config_read_failed"
                }
                runOnUiThread {
                    // Activity 销毁后的旧结果不再发送给已断开的 Flutter 通道。
                    if (pendingConfig === reply) {
                        pendingConfig = null
                        if (failure == null) reply.success(value)
                        else reply.error(failure, "读取配置文件失败，请重新选择", null)
                    }
                }
            }, "oas-config-reader").start()
        } catch (_: Exception) {
            pendingConfig = null
            reply.error("config_read_failed", "读取配置文件失败，请重新选择", null)
        }
    }

    override fun onDestroy() {
        finishShizukuRequest("failed")
        pendingConfig?.error("config_read_failed", "读取配置文件失败，请重新选择", null)
        pendingConfig = null
        super.onDestroy()
    }

    private fun installApk(path: String): Boolean {
        return try {
            val file = File(path)
            if (!file.isFile || file.length() <= 0L) {
                Log.w(TAG, "installApk: missing file $path")
                return false
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
                !packageManager.canRequestPackageInstalls()
            ) {
                val permIntent = Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:$packageName")
                ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                startActivity(permIntent)
                return false
            }
            val uri = FileProvider.getUriForFile(this, "$packageName.fileprovider", file)
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(intent)
            true
        } catch (error: Throwable) {
            Log.w(TAG, "installApk failed: $path", error)
            false
        }
    }

    private fun openSystemPage(page: String): Boolean {
        return try {
            val intent = when (page) {
                "notification" -> Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
                "app_detail" -> Intent(
                    Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:$packageName"),
                )
                "shizuku" -> packageManager.getLaunchIntentForPackage("moe.shizuku.privileged.api")
                    ?: return false
                else -> return false
            }
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(intent)
            true
        } catch (error: Throwable) {
            Log.w(TAG, "open system page failed: $page", error)
            false
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 隐藏虚拟屏授权结果需要回到这个 Activity
        HiddenDisplay.currentActivity = this
        VdHostDisplay.application = applicationContext
        // 后台运行：Python 与任务循环跑在 ForegroundService 里，关掉界面也不停
        requestNotificationPermissionIfNeeded()
        OasForegroundService.start(this)
        // Android 16 targetSdk 36：mediaProjection 前台服务必须等录屏授权通过后再起，
        // 否则 startForeground 会抛 SecurityException（android:project_media 权限尚未授予）。
        autoRequestHiddenDisplay()
    }


    /**
     * 启动后是否自动申请录屏授权：默认**不申请**（避免每次启动弹系统授权框）。
     * 需要隐藏屏的用户在设置里打开 `hidden_auto` 后才会申请一次。
     */
    private fun autoRequestHiddenDisplay() {
        val enabled = getSharedPreferences("oasx", MODE_PRIVATE).getBoolean("hidden_auto", false)
        if (!enabled) {
            Log.i(TAG, "auto hidden display request disabled (popup-free mode)")
            return
        }
        window.decorView.postDelayed({
            try {
                if (HiddenDisplay.currentDisplayId() < 0) {
                    HiddenDisplay.ensure(this)
                }
            } catch (error: Throwable) {
                Log.w(TAG, "auto request hidden display failed", error)
            }
        }, 1500)
    }

    private fun requestNotificationPermissionIfNeeded() {
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) !=
            android.content.pm.PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 1001)
        }
    }

    /** 兼容旧调用：Python 现在由 OasForegroundService 负责启动。 */
    @Suppress("unused")
    private fun startPythonBackend() {
        Thread {
            try {
                if (!Python.isStarted()) {
                    Python.start(AndroidPlatform(applicationContext))
                }
                val py = Python.getInstance()
                val result = py.getModule("oas_mobile.server").callAttr("start", PYTHON_SERVER_PORT)
                Log.i(TAG, "python backend: $result")
            } catch (error: Throwable) {
                Log.e(TAG, "python backend start failed", error)
            }
        }.start()
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == CONFIG_REQUEST_CODE) {
            val reply = pendingConfig ?: return
            if (resultCode == RESULT_CANCELED) {
                pendingConfig = null
                reply.success(null)
            } else {
                val uri = data?.data
                if (resultCode != RESULT_OK || uri == null) {
                    pendingConfig = null
                    reply.error("config_read_failed", "读取配置文件失败，请重新选择", null)
                } else {
                    readConfig(uri, reply)
                }
            }
            return
        }
        if (requestCode == HiddenDisplay.REQUEST_CODE) {
            val ok = HiddenDisplay.onActivityResult(resultCode, data)
            Log.i(TAG, "hidden display consent ok=$ok")
        }
    }


    companion object {
        private const val TAG = "OasPython"
        private const val CONFIG_REQUEST_CODE = 4207
        private const val SHIZUKU_REQUEST_CODE = 4208
        private const val CONFIG_MAX_BYTES = 4 * 1024 * 1024
        const val PYTHON_SERVER_PORT = 22267
    }
}
