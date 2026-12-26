package com.overmind.browser

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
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
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast

class MainActivity : Activity() {
    private lateinit var server: EditText
    private lateinit var pairingCode: EditText
    private lateinit var browser: WebView
    private lateinit var status: TextView
    private lateinit var connectButton: Button
    private lateinit var setupScroll: ScrollView
    private var pageHttpError = false
    private val ink = Color.rgb(14, 18, 30)
    private val panel = Color.rgb(25, 32, 49)
    private val accent = Color.rgb(105, 224, 190)
    private val muted = Color.rgb(166, 179, 201)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = ink
        window.navigationBarColor = ink
        val prefs = getSharedPreferences("overmind", MODE_PRIVATE)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(ink)
            setPadding(dp(18), dp(18), dp(18), dp(10))
        }
        setupScroll = ScrollView(this)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, 0, 0, dp(14))
        }
        content.addView(TextView(this).apply {
            text = "◈  OVERMIND"
            textSize = 13f
            setTextColor(accent)
            typeface = Typeface.DEFAULT_BOLD
            letterSpacing = .16f
        })
        content.addView(TextView(this).apply {
            text = "Browser Control"
            textSize = 29f
            setTextColor(Color.WHITE)
            typeface = Typeface.create("sans-serif", Typeface.BOLD)
            setPadding(0, dp(8), 0, dp(4))
        })
        content.addView(TextView(this).apply {
            text = "Điều khiển trình duyệt từ điện thoại. Engine chạy trên InstaBox."
            textSize = 14f
            setTextColor(muted)
        })

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(16))
            background = rounded(panel, 18)
        }
        card.addView(sectionTitle("KẾT NỐI INSTABOX"))
        card.addView(label("Địa chỉ HTTPS của máy chủ"))
        server = EditText(this).apply {
            setSingleLine(true)
            textSize = 14f
            hint = "https://<port>-<id>.instabox.tech"
            setHintTextColor(muted)
            setTextColor(Color.WHITE)
            setPadding(dp(12), 0, dp(12), 0)
            background = rounded(Color.rgb(36, 45, 65), 12)
            setText(prefs.getString("server_url", ""))
        }
        card.addView(server, fieldParams())
        card.addView(label("Mã ghép nối hiển thị trong Terminal"))
        pairingCode = EditText(this).apply {
            setSingleLine(true)
            textSize = 16f
            letterSpacing = .12f
            hint = "Nhập mã ghép nối"
            setHintTextColor(muted)
            setTextColor(Color.WHITE)
            setPadding(dp(12), 0, dp(12), 0)
            background = rounded(Color.rgb(36, 45, 65), 12)
            setText("")
        }
        card.addView(pairingCode, fieldParams())
        connectButton = Button(this).apply {
            text = "KẾT NỐI MÁY CHỦ"
            isAllCaps = false
            textSize = 15f
            setTextColor(ink)
            background = rounded(accent, 14)
            setOnClickListener { connectToServer() }
        }
        card.addView(connectButton, buttonParams())
        content.addView(card, marginParams(20))

        status = TextView(this).apply {
            text = "●  Chưa kết nối"
            textSize = 13f
            setTextColor(muted)
            setPadding(0, dp(12), 0, dp(4))
        }
        content.addView(status)

        val guide = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(14))
            background = rounded(Color.rgb(21, 39, 48), 16)
        }
        guide.addView(sectionTitle("KẾT NỐI TRONG 3 BƯỚC"))
        guide.addView(body("01   Khởi động OVERMIND trong Terminal của InstaBox."))
        guide.addView(body("02   Publish cổng 8765 bằng HTTPS, ưu tiên chế độ private."))
        guide.addView(body("03   Dán URL HTTPS và mã ghép nối vào đây."))
        guide.addView(body("Không nhập API key tài khoản InstaBox vào ứng dụng."))
        content.addView(guide, marginParams(12))
        setupScroll.addView(content)
        root.addView(setupScroll, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))

        browser = WebView(this).apply {
            visibility = View.GONE
            setBackgroundColor(ink)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.javaScriptCanOpenWindowsAutomatically = false
            settings.setSupportMultipleWindows(false)
            webChromeClient = WebChromeClient()
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                    val uri = request?.url ?: return true
                    return uri.scheme != "https"
                }
            }
        }
        root.addView(browser, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))
        val back = Button(this).apply {
            text = "←  Thiết lập kết nối"
            isAllCaps = false
            setTextColor(Color.WHITE)
            background = rounded(panel, 12)
            visibility = View.GONE
            setOnClickListener {
                browser.visibility = View.GONE
                setupScroll.visibility = View.VISIBLE
                this.visibility = View.GONE
            }
        }
        root.addView(back, buttonParams())
        browser.tag = back
        setContentView(root)
    }

    private fun connectToServer() {
        val base = server.text.toString().trim().trimEnd('/')
        val code = pairingCode.text.toString().trim()
        val uri = runCatching { android.net.Uri.parse(base) }.getOrNull()
        if (uri == null || uri.scheme != "https" || uri.host.isNullOrBlank()) {
            Toast.makeText(this, "Cần URL HTTPS hợp lệ từ InstaBox Port", Toast.LENGTH_LONG).show()
            return
        }
        if (code.length < 6 || code.length > 64) {
            Toast.makeText(this, "Mã ghép nối không hợp lệ", Toast.LENGTH_SHORT).show()
            return
        }
        // Do not persist the private InstaBox URL token or pairing code.
        // They grant access and should be re-entered when a new session is needed.
        val safeBase = uri.buildUpon().clearQuery().fragment(null).build().toString()
        getSharedPreferences("overmind", MODE_PRIVATE).edit()
            .putString("server_url", safeBase).remove("pair_code").apply()
        status.text = "●  Đang xác thực với InstaBox…"
        connectButton.isEnabled = false
        setupScroll.visibility = View.GONE
        browser.visibility = View.VISIBLE
        (browser.tag as? View)?.visibility = View.VISIBLE
        pageHttpError = false
        browser.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                connectButton.isEnabled = true
                if (!pageHttpError) {
                    status.text = "●  Đã mở phiên kết nối."
                    status.setTextColor(accent)
                }
            }
            override fun onReceivedHttpError(
                view: WebView?, request: WebResourceRequest?,
                errorResponse: android.webkit.WebResourceResponse?
            ) {
                if (request?.isForMainFrame == true) {
                    pageHttpError = true
                    connectButton.isEnabled = true
                    status.text = "●  Máy chủ từ chối kết nối. Kiểm tra mã ghép nối/private URL."
                    status.setTextColor(Color.rgb(255, 150, 140))
                }
            }
            override fun onReceivedError(view: WebView?, request: WebResourceRequest?,
                                         error: android.webkit.WebResourceError?) {
                if (request?.isForMainFrame == true) {
                    connectButton.isEnabled = true
                    status.text = "●  Lỗi kết nối. Kiểm tra máy và URL/cổng."
                    status.setTextColor(Color.rgb(255, 150, 140))
                }
            }
        }
        val pairUri = uri.buildUpon().appendPath("pair").build()
        val postBody = "code=" + android.net.Uri.encode(code)
        browser.postUrl(pairUri.toString(), postBody.toByteArray(Charsets.UTF_8))
    }

    private fun sectionTitle(value: String) = TextView(this).apply {
        text = value; textSize = 11f; letterSpacing = .12f
        setTextColor(accent); typeface = Typeface.DEFAULT_BOLD
        setPadding(0, 0, 0, dp(12))
    }
    private fun label(value: String) = TextView(this).apply {
        text = value; textSize = 13f; setTextColor(muted)
        setPadding(0, dp(8), 0, dp(7))
    }
    private fun body(value: String) = TextView(this).apply {
        text = value; textSize = 13f; setTextColor(Color.rgb(213, 222, 237))
        setPadding(0, 0, 0, dp(9))
    }
    private fun rounded(color: Int, radius: Int) = GradientDrawable().apply {
        setColor(color); cornerRadius = dp(radius).toFloat()
    }
    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()
    private fun fieldParams() = LinearLayout.LayoutParams(
        ViewGroup.LayoutParams.MATCH_PARENT, dp(48)).apply { bottomMargin = dp(4) }
    private fun buttonParams() = LinearLayout.LayoutParams(
        ViewGroup.LayoutParams.MATCH_PARENT, dp(50)).apply { topMargin = dp(14) }
    private fun marginParams(top: Int) = LinearLayout.LayoutParams(
        ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
    ).apply { topMargin = dp(top) }

    override fun onBackPressed() {
        if (::browser.isInitialized && browser.visibility == View.VISIBLE && browser.canGoBack()) {
            browser.goBack()
        } else super.onBackPressed()
    }
    override fun onDestroy() {
        if (::browser.isInitialized) browser.destroy()
        super.onDestroy()
    }
}
