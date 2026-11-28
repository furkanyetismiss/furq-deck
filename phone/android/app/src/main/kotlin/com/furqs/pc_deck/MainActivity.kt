package com.furqs.pc_deck

import android.content.pm.PackageManager
import android.os.Build
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

/**
 * Android 16+ guards LAN access behind ACCESS_LOCAL_NETWORK; without it the
 * WebView silently fails to reach the PC. Dart asks for it over a channel.
 */
class MainActivity : FlutterActivity() {
    private var pending: MethodChannel.Result? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, CHANNEL).setMethodCallHandler { call, result ->
            when (call.method) {
                "requestLocalNetwork" -> requestLocalNetwork(result)
                else -> result.notImplemented()
            }
        }
    }

    private fun requestLocalNetwork(result: MethodChannel.Result) {
        val granted = Build.VERSION.SDK_INT < MIN_SDK_WITH_PERMISSION ||
            checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED
        if (granted) {
            result.success(true)
            return
        }
        pending?.success(false) // a newer request supersedes an unanswered one
        pending = result
        requestPermissions(arrayOf(PERMISSION), REQUEST_CODE)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQUEST_CODE) return
        pending?.success(grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED)
        pending = null
    }

    companion object {
        private const val CHANNEL = "furqdeck/permissions"
        private const val PERMISSION = "android.permission.ACCESS_LOCAL_NETWORK"
        private const val MIN_SDK_WITH_PERMISSION = 36
        private const val REQUEST_CODE = 4107
    }
}
