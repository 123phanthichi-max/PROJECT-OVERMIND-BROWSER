package com.overmind.browser

import android.app.Activity
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast

class MainActivity : Activity() {
    private lateinit var address: EditText
    private lateinit var browser: WebView
    private lateinit var status: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val prefs = getSharedPreferences("overmind", MODE_PRIVATE)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(16, 18, 16, 8)
        }
        val heading = TextView(this).apply {
            text = "OVERMIND BROWSER"
            textSize = 20f
        }
        address = EditText(this).apply {
            singleLine = true
            hint = "https://your-browser-server.example"
            setText(prefs.getString("server_url", ""))
            textSize = 14f
        }
        val connect = Button(this).apply {
            text = "Kết nối máy chủ"
            setOnClickListener { connectToServer() }
        }
        status = TextView(this).apply {
            text = "Nhập địa chỉ dashboard của máy chủ Overmind."
            textSize = 13f
            setPadding(0, 4, 0, 8)
        }
        browser = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.javaScriptCanOpenWindowsAutomatically = false
            settings.setSupportMultipleWindows(false)
            webChromeClient = WebChromeClient()
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(
                    view: WebView?,
                    request: WebResourceRequest?
                ): Boolean {
                    val scheme = request?.url?.scheme?.lowercase()
                    return scheme != "https" && scheme != "http"
                }
            }
        }

        root.addView(heading)
        root.addView(address, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))
        root.addView(connect)
        root.addView(status)
        root.addView(browser, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))
        setContentView(root)

        val saved = prefs.getString("server_url", "").orEmpty()
        if (saved.isNotBlank()) address.setText(saved)
    }

    private fun connectToServer() {
        val raw = address.text.toString().trim()
        val normalized = if (raw.startsWith("https://") || raw.startsWith("http://")) raw
                         else "https://$raw"
        val uri = runCatching { android.net.Uri.parse(normalized) }.getOrNull()
        if (uri == null || (uri.scheme != "https" && uri.scheme != "http") ||
            uri.host.isNullOrBlank()) {
            Toast.makeText(this, "Địa chỉ máy chủ không hợp lệ", Toast.LENGTH_SHORT).show()
            return
        }
        if (uri.scheme == "http" && uri.host != "localhost" &&
            uri.host != "127.0.0.1") {
            Toast.makeText(this, "Máy chủ từ xa cần HTTPS", Toast.LENGTH_LONG).show()
            return
        }
        getSharedPreferences("overmind", MODE_PRIVATE).edit()
            .putString("server_url", normalized).apply()
        status.text = "Đang mở dashboard: $normalized"
        browser.visibility = View.VISIBLE
        browser.loadUrl(normalized)
    }

    override fun onBackPressed() {
        if (::browser.isInitialized && browser.canGoBack()) browser.goBack()
        else super.onBackPressed()
    }

    override fun onDestroy() {
        if (::browser.isInitialized) browser.destroy()
        super.onDestroy()
    }
}
