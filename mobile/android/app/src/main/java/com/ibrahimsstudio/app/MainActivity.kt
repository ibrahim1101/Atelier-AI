package com.ibrahimsstudio.app

import android.animation.ObjectAnimator
import android.animation.PropertyValuesHolder
import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.animation.AccelerateDecelerateInterpolator
import android.view.animation.DecelerateInterpolator
import androidx.activity.OnBackPressedCallback
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import org.json.JSONObject
import java.net.ConnectException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException
import java.net.URL
import kotlin.concurrent.thread

/**
 * Ultra-minimal, obsidian-styled native Android companion for Atelier AI.
 * - Full Android 15 edge-to-edge safe-area insets (never overlaps clock/cutout/nav bar).
 * - Animated standby screen with breathing orbital halo, Wake-on-LAN pulse & Standalone Mode.
 * - Properly bounded slide-up bottom-sheet with pinned header/footer (never clips buttons).
 * - Smooth crossfade into the live animated Atelier AI mobile workspace.
 */
class MainActivity : AppCompatActivity() {

    private lateinit var rootFrame: FrameLayout
    private lateinit var topBar: LinearLayout
    private lateinit var webView: WebView
    private lateinit var standbyView: FrameLayout
    private lateinit var sheetScrim: FrameLayout
    private lateinit var sheetCard: LinearLayout
    private lateinit var wolScrim: FrameLayout
    private lateinit var wolCard: LinearLayout
    private lateinit var wolReasonText: TextView
    private lateinit var statusDot: View
    private lateinit var statusLabel: TextView
    private lateinit var standbySubtitle: TextView
    private lateinit var wakeMainBtn: TextView
    private lateinit var haloView: View
    private var haloAnim: ObjectAnimator? = null
    private var ringAnim: ObjectAnimator? = null
    private var dotAnim: ObjectAnimator? = null
    private lateinit var ringView: View
    private var pageHadError = false
    private var sheetVisible = false
    private var wolSheetVisible = false
    private var activeBaseUrl: String = ""
    @Volatile private var currentWebUrl: String = ""
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private val prefs by lazy { getSharedPreferences("ibrahims_studio", MODE_PRIVATE) }

    private fun isStandalonePage(): Boolean =
        currentWebUrl.startsWith("file:///android_asset/") || activeBaseUrl.startsWith("file:///android_asset")

    private fun isSameOrigin(candidateUrl: String, baseUrl: String): Boolean {
        if (candidateUrl.isBlank() || baseUrl.isBlank()) return false
        if (candidateUrl.startsWith("file:///android_asset/") && baseUrl.startsWith("file:///android_asset")) return true
        return try {
            val a = Uri.parse(candidateUrl)
            val b = Uri.parse(baseUrl)
            val portA = if (a.port != -1) a.port else if (a.scheme == "https") 443 else 80
            val portB = if (b.port != -1) b.port else if (b.scheme == "https") 443 else 80
            a.scheme.equals(b.scheme, ignoreCase = true) &&
                a.host.equals(b.host, ignoreCase = true) &&
                portA == portB
        } catch (_: Exception) { false }
    }

    private inner class StudioBridge {
        @JavascriptInterface
        fun getPin(): String {
            if (!isSameOrigin(currentWebUrl, activeBaseUrl)) return ""
            return (prefs.getString("pin", "") ?: "").trim()
        }

        @JavascriptInterface
        fun savePin(newPin: String) {
            if (!isSameOrigin(currentWebUrl, activeBaseUrl)) return
            prefs.edit().putString("pin", newPin.trim()).apply()
        }

        @JavascriptInterface
        fun openConnectionSettings() {
            if (!isSameOrigin(currentWebUrl, activeBaseUrl) && !isStandalonePage()) return
            runOnUiThread { toggleSettings(true) }
        }

        @JavascriptInterface
        fun goStandby() {
            prefs.edit().putBoolean("use_standalone", false).apply()
            runOnUiThread { showStandby("Choose Standalone Mode or connect to your Atelier AI server.") }
        }

        @JavascriptInterface
        fun getOllamaUrl(): String = (prefs.getString("direct_ollama", "") ?: "").trim()

        @JavascriptInterface
        fun getComfyUrl(): String = (prefs.getString("direct_comfy", "") ?: "").trim()

        @JavascriptInterface
        fun saveDirectUrls(ollama: String, comfy: String) {
            prefs.edit()
                .putString("direct_ollama", ollama.trim())
                .putString("direct_comfy", comfy.trim())
                .apply()
        }
    }

    private sealed class PingResult {
        data class Ok(val pinRequired: Boolean, val remoteMode: Boolean) : PingResult()
        data class Fail(val reason: String, val code: Int = 0) : PingResult()
    }

    private val cBg = Color.parseColor("#0A0B0E")
    private val cSurface = Color.parseColor("#13151B")
    private val cElevated = Color.parseColor("#1B1E27")
    private val cBorder = Color.parseColor("#1FFFFFFF")
    private val cBorderAccent = Color.parseColor("#73E59164")
    private val cAccent = Color.parseColor("#E59164")
    private val cAccentSoft = Color.parseColor("#24E59164")
    private val cText = Color.parseColor("#F4F3F0")
    private val cMuted = Color.parseColor("#8A8F9D")
    private val cGood = Color.parseColor("#6EE7B7")
    private val cWarn = Color.parseColor("#F6C96C")
    private val cBad = Color.parseColor("#F28B8B")

    private val filePicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
        val uris = WebChromeClient.FileChooserParams.parseResult(res.resultCode, res.data)
        fileCallback?.onReceiveValue(uris)
        fileCallback = null
    }

    private fun dp(v: Int): Int = TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics
    ).toInt()

    private fun rounded(fill: Int, radiusDp: Int, strokeColor: Int = Color.TRANSPARENT, strokeDp: Int = 1): GradientDrawable =
        GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = dp(radiusDp).toFloat()
            setColor(fill)
            if (strokeColor != Color.TRANSPARENT) setStroke(dp(strokeDp), strokeColor)
        }

    @SuppressLint("ClickableViewAccessibility")
    private fun makeTactile(view: View, onClick: () -> Unit) {
        view.setOnTouchListener { v, ev ->
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    v.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    v.animate().scaleX(0.95f).scaleY(0.95f).setDuration(90).start()
                }
                MotionEvent.ACTION_UP -> {
                    v.animate().scaleX(1f).scaleY(1f).setDuration(140).setInterpolator(DecelerateInterpolator()).start()
                    onClick()
                }
                MotionEvent.ACTION_CANCEL -> v.animate().scaleX(1f).scaleY(1f).setDuration(140).start()
            }
            true
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // True edge-to-edge with crisp light icons on dark obsidian canvas
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).apply {
            isAppearanceLightStatusBars = false
            isAppearanceLightNavigationBars = false
        }

        rootFrame = FrameLayout(this).apply { setBackgroundColor(cBg) }

        val mainCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT
            )
        }

        // Minimalist floating top bar
        topBar = buildTopBar()

        // Content container (crossfades between Standby & Live WebView)
        val stage = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }

        webView = WebView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(cBg)
            alpha = 0f
            visibility = View.GONE
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.useWideViewPort = true
            settings.loadWithOverviewMode = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            @Suppress("DEPRECATION")
            settings.allowFileAccessFromFileURLs = false
            @Suppress("DEPRECATION")
            settings.allowUniversalAccessFromFileURLs = false
            settings.userAgentString = settings.userAgentString + " IbrahimStudioAndroid/1.0"
            WebView.setWebContentsDebuggingEnabled(false)
            addJavascriptInterface(StudioBridge(), "StudioNative")
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                    val target = request?.url?.toString() ?: return false
                    if (isSameOrigin(target, activeBaseUrl)) return false
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(target)))
                    } catch (_: Exception) {}
                    return true
                }

                override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                    super.onPageStarted(view, url, favicon)
                    currentWebUrl = url ?: ""
                }

                override fun onPageFinished(view: WebView?, url: String?) {
                    super.onPageFinished(view, url)
                    currentWebUrl = url ?: ""
                    if (pageHadError) return
                    showLiveView()
                    setStatus("ONLINE", cGood)
                }

                override fun onReceivedError(view: WebView?, req: WebResourceRequest?, err: WebResourceError?) {
                    if (req?.isForMainFrame == true) {
                        pageHadError = true
                        showStandby("PC appears offline or sleeping.\nTap Wake PC to boot and connect.")
                        setStatus("OFFLINE", cBad)
                    }
                }
            }
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(
                    view: WebView?, callback: ValueCallback<Array<Uri>>?, params: FileChooserParams?
                ): Boolean {
                    fileCallback?.onReceiveValue(null)
                    fileCallback = callback
                    val intent = params?.createIntent() ?: Intent(Intent.ACTION_GET_CONTENT).apply { type = "image/*" }
                    filePicker.launch(intent)
                    return true
                }
            }
        }

        standbyView = buildStandbyScreen()
        stage.addView(standbyView)
        stage.addView(webView)

        mainCol.addView(topBar)
        mainCol.addView(stage)
        rootFrame.addView(mainCol)

        // Custom sleek slide-up bottom-sheet settings
        sheetScrim = buildSettingsSheet()
        rootFrame.addView(sheetScrim)

        // Custom sleek WoL confirmation sheet (never sends WoL without asking!)
        wolScrim = buildWolConfirmSheet()
        rootFrame.addView(wolScrim)

        // Safe-area insets: NEVER collide with clock, camera notch/pill, gesture bar, or keyboard
        ViewCompat.setOnApplyWindowInsetsListener(rootFrame) { _, insets ->
            val sys = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout()
            )
            val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
            val bottomSafe = maxOf(sys.bottom, ime.bottom)
            mainCol.setPadding(sys.left, sys.top, sys.right, bottomSafe)
            val availH = resources.displayMetrics.heightPixels - sys.top - bottomSafe - dp(24)
            val maxSheetH = maxOf(dp(300), minOf((resources.displayMetrics.heightPixels * 0.84f).toInt(), availH))
            (sheetCard.layoutParams as FrameLayout.LayoutParams).apply {
                height = maxSheetH
                bottomMargin = bottomSafe
                sheetCard.layoutParams = this
            }
            sheetCard.setPadding(dp(20), dp(12), dp(20), dp(14))
            wolCard.setPadding(dp(22), dp(14), dp(22), dp(24) + bottomSafe)
            insets
        }

        setContentView(rootFrame)
        startHaloAnimation()

        // Modern predictive-back-safe dispatcher (closes overlays/lightboxes cleanly before exiting!)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (wolSheetVisible) { toggleWolConfirm(false); return }
                if (sheetVisible) { toggleSettings(false); return }
                if (webView.visibility == View.VISIBLE) {
                    webView.evaluateJavascript("(function(){return (window.__atelierBack && window.__atelierBack()) ? '1' : '0';})()") { res ->
                        if (res == "\"1\"" || res == "1") return@evaluateJavascript
                        if (webView.canGoBack()) {
                            webView.goBack()
                        } else {
                            isEnabled = false
                            onBackPressedDispatcher.onBackPressed()
                            isEnabled = true
                        }
                    }
                    return
                }
                isEnabled = false
                onBackPressedDispatcher.onBackPressed()
                isEnabled = true
            }
        })

        // Honor saved Standalone Mode directly; otherwise auto-discover PC server
        if (prefs.getBoolean("use_standalone", false)) {
            launchStandalone()
        } else {
            autoConnect(openSetupOnMiss = false)
        }
    }

    private fun buildTopBar(): LinearLayout {
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(12), dp(16), dp(10))
            setBackgroundColor(cBg)
        }

        val brandMark = TextView(this).apply {
            text = "A·"
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor("#F3C1A2"))
            gravity = Gravity.CENTER
            background = rounded(cAccentSoft, 10, cBorderAccent, 1)
            layoutParams = LinearLayout.LayoutParams(dp(32), dp(32)).apply { marginEnd = dp(10) }
        }

        val titleCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        val titleTxt = TextView(this).apply {
            text = "Atelier AI"
            textSize = 15.5f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(cText)
            letterSpacing = -0.02f
        }
        val statusRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(2), 0, 0)
        }
        statusDot = View(this).apply {
            background = rounded(cMuted, 99)
            layoutParams = LinearLayout.LayoutParams(dp(6), dp(6)).apply { marginEnd = dp(5) }
        }
        statusLabel = TextView(this).apply {
            text = "STANDBY"
            textSize = 10f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(cMuted)
            letterSpacing = 0.08f
        }
        statusRow.addView(statusDot)
        statusRow.addView(statusLabel)
        titleCol.addView(titleTxt)
        titleCol.addView(statusRow)

        val wakeChip = TextView(this).apply {
            text = "⟳ Check PC"
            textSize = 12f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setTextColor(Color.parseColor("#FFD9C4"))
            setPadding(dp(13), dp(8), dp(13), dp(8))
            background = rounded(cAccentSoft, 99, cBorderAccent, 1)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(8) }
        }
        makeTactile(wakeChip) { autoConnect(openSetupOnMiss = false, askWolIfOffline = true) }

        val gearChip = TextView(this).apply {
            text = "⚙"
            textSize = 15f
            setTextColor(cText)
            gravity = Gravity.CENTER
            background = rounded(cSurface, 99, cBorder, 1)
            layoutParams = LinearLayout.LayoutParams(dp(36), dp(36))
        }
        makeTactile(gearChip) { toggleSettings(true) }

        bar.addView(brandMark)
        bar.addView(titleCol)
        bar.addView(wakeChip)
        bar.addView(gearChip)
        return bar
    }

    private fun buildStandbyScreen(): FrameLayout {
        val frame = FrameLayout(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT
            )
        }
        val center = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(28), 0, dp(28), dp(28))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER
            )
        }

        // Animated breathing dual-ring orbital orb behind brand mark
        val orbContainer = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(168), dp(168)).apply { bottomMargin = dp(14) }
        }
        haloView = View(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                gradientType = GradientDrawable.RADIAL_GRADIENT
                gradientRadius = dp(84).toFloat()
                colors = intArrayOf(Color.parseColor("#66E59164"), Color.parseColor("#00E59164"))
            }
            layoutParams = FrameLayout.LayoutParams(dp(168), dp(168), Gravity.CENTER)
        }
        ringView = View(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.TRANSPARENT)
                setStroke(dp(1), Color.parseColor("#38E59164"))
            }
            layoutParams = FrameLayout.LayoutParams(dp(120), dp(120), Gravity.CENTER)
        }
        val coreOrb = TextView(this).apply {
            text = "A·"
            textSize = 34f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor("#F5C8AC"))
            gravity = Gravity.CENTER
            background = rounded(cSurface, 26, cBorderAccent, 1)
            layoutParams = FrameLayout.LayoutParams(dp(84), dp(84), Gravity.CENTER)
        }
        orbContainer.addView(haloView)
        orbContainer.addView(ringView)
        orbContainer.addView(coreOrb)

        val heading = TextView(this).apply {
            text = "Atelier AI"
            textSize = 29f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(cText)
            letterSpacing = -0.03f
            gravity = Gravity.CENTER
        }
        standbySubtitle = TextView(this).apply {
            text = "Connect directly to any Ollama & ComfyUI server, or wake your host PC."
            textSize = 14f
            setTextColor(cMuted)
            gravity = Gravity.CENTER
            setLineSpacing(dp(4).toFloat(), 1f)
            setPadding(dp(8), dp(10), dp(8), dp(28))
        }

        val quickStandaloneBtn = TextView(this).apply {
            text = "Launch Standalone Mode"
            textSize = 15f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(Color.parseColor("#18110C"))
            gravity = Gravity.CENTER
            background = rounded(cAccent, 18)
            setPadding(dp(24), dp(16), dp(24), dp(16))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(12) }
        }
        makeTactile(quickStandaloneBtn) { launchStandalone() }

        wakeMainBtn = TextView(this).apply {
            text = "Check PC Status & Connect"
            textSize = 14f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setTextColor(cText)
            gravity = Gravity.CENTER
            background = rounded(cSurface, 16, cBorder, 1)
            setPadding(dp(22), dp(14), dp(22), dp(14))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(10) }
        }
        makeTactile(wakeMainBtn) { autoConnect(openSetupOnMiss = false, askWolIfOffline = true) }

        val cfgBtn = TextView(this).apply {
            text = "Connection & Wake-on-LAN Setup"
            textSize = 13.5f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setTextColor(Color.parseColor("#FFD9C4"))
            gravity = Gravity.CENTER
            background = rounded(cAccentSoft, 16, cBorderAccent, 1)
            setPadding(dp(20), dp(13), dp(20), dp(13))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(8) }
        }
        makeTactile(cfgBtn) { toggleSettings(true) }

        val retryBtn = TextView(this).apply {
            text = "Scan Home Wi-Fi / Retry"
            textSize = 12.5f
            setTextColor(cMuted)
            gravity = Gravity.CENTER
            setPadding(dp(12), dp(10), dp(12), dp(10))
        }
        makeTactile(retryBtn) { autoConnect(openSetupOnMiss = false) }

        center.addView(orbContainer)
        center.addView(heading)
        center.addView(standbySubtitle)
        center.addView(quickStandaloneBtn)
        center.addView(wakeMainBtn)
        center.addView(cfgBtn)
        center.addView(retryBtn)
        frame.addView(center)

        // Subtle entrance animation
        center.alpha = 0f
        center.translationY = dp(18).toFloat()
        center.animate().alpha(1f).translationY(0f).setDuration(420).setInterpolator(DecelerateInterpolator()).start()
        return frame
    }

    private fun buildSettingsSheet(): FrameLayout {
        val scrim = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#B0000000"))
            visibility = View.GONE
            alpha = 0f
            setOnClickListener { toggleSettings(false) }
        }

        val maxSheetHeight = (resources.displayMetrics.heightPixels * 0.84f).toInt()
        sheetCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                cornerRadii = floatArrayOf(
                    dp(26).toFloat(), dp(26).toFloat(),
                    dp(26).toFloat(), dp(26).toFloat(),
                    0f, 0f, 0f, 0f
                )
                setColor(cSurface)
                setStroke(dp(1), cBorder)
            }
            isClickable = true
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, maxSheetHeight, Gravity.BOTTOM
            )
            translationY = dp(860).toFloat()
        }

        val handle = View(this).apply {
            background = rounded(Color.parseColor("#44FFFFFF"), 99)
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                bottomMargin = dp(14)
            }
        }
        val title = TextView(this).apply {
            text = "Connection Setup"
            textSize = 19f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(cText)
            setPadding(0, 0, 0, dp(3))
        }
        val sub = TextView(this).apply {
            text = "Connect directly to ANY Ollama + ComfyUI endpoints in Standalone Mode, or link an Atelier AI PC server below."
            textSize = 12f
            setTextColor(cMuted)
            setPadding(0, 0, 0, dp(10))
        }

        // Scrollable body constrained by weight=1f so header & footer buttons NEVER clip!
        val scroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f
            )
            isFillViewport = false
            overScrollMode = View.OVER_SCROLL_IF_CONTENT_SCROLLS
        }
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, 0, 0, dp(14))
        }

        fun labeledInput(label: String, hint: String, key: String, def: String, secret: Boolean = false): EditText {
            val lbl = TextView(this).apply {
                text = label
                textSize = 11.5f
                setTextColor(cMuted)
                setPadding(dp(2), dp(8), 0, dp(4))
            }
            val et = EditText(this).apply {
                this.hint = hint
                setHintTextColor(Color.parseColor("#55FFFFFF"))
                setTextColor(cText)
                textSize = 14.5f
                setText(prefs.getString(key, def))
                setPadding(dp(14), dp(12), dp(14), dp(12))
                background = rounded(Color.parseColor("#0D0F14"), 12, cBorder, 1)
                isSingleLine = true
                if (secret) inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            }
            form.addView(lbl)
            form.addView(et)
            return et
        }

        val ollamaIn = labeledInput("Direct Ollama URL (Standalone Mode)", "http://192.168.1.50:11434", "direct_ollama", "")
        val comfyIn = labeledInput("Direct ComfyUI URL (Standalone Mode)", "http://192.168.1.50:8188", "direct_comfy", "")
        val standaloneBtn = TextView(this).apply {
            text = "Launch Standalone Mode (No PC Studio)"
            textSize = 13.5f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(cAccent)
            gravity = Gravity.CENTER
            background = rounded(cAccentSoft, 12, cBorderAccent, 1)
            setPadding(0, dp(12), 0, dp(12))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(10); bottomMargin = dp(6) }
        }
        makeTactile(standaloneBtn) {
            prefs.edit()
                .putString("direct_ollama", ollamaIn.text.toString().trim())
                .putString("direct_comfy", comfyIn.text.toString().trim())
                .putBoolean("use_standalone", true)
                .apply()
            toggleSettings(false)
            launchStandalone()
        }
        form.addView(standaloneBtn)

        val hostIn = labeledInput("Optional Atelier AI Server IP / Host", "LAN, VPN, or direct IP", "host", "")
        val portIn = labeledInput("Studio Port", "8765", "port", "8765")
        val macIn = labeledInput("PC MAC Address (WoL)", "AA:BB:CC:DD:EE:FF", "mac", "")
        val bcastIn = labeledInput("Broadcast IP", "192.168.1.255", "broadcast", "255.255.255.255")
        val relayIn = labeledInput("Optional Wake Relay URL", "http://host:8767/wake", "wol_relay_url", "")
        val pinIn = labeledInput("Remote PIN", "PIN from PC Settings", "pin", "", secret = true)

        // Sticky bottom action footer (ALWAYS visible above keyboard/nav bar!)
        val footer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, dp(10), 0, 0)
        }
        val divider = View(this).apply {
            setBackgroundColor(cBorder)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(1)).apply {
                bottomMargin = dp(10)
            }
        }
        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val closeBtn = TextView(this).apply {
            text = "Close"
            textSize = 14f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setTextColor(cMuted)
            gravity = Gravity.CENTER
            background = rounded(cElevated, 14, cBorder, 1)
            setPadding(dp(18), dp(13), dp(18), dp(13))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(10) }
        }
        makeTactile(closeBtn) { toggleSettings(false) }

        val saveBtn = TextView(this).apply {
            text = "Save & Connect"
            textSize = 14.5f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(Color.parseColor("#18110C"))
            gravity = Gravity.CENTER
            background = rounded(cAccent, 14)
            setPadding(0, dp(13), 0, dp(13))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        makeTactile(saveBtn) {
            val (cleanHost, cleanPort) = parseHostPort(hostIn.text.toString(), portIn.text.toString())
            hostIn.setText(cleanHost)
            portIn.setText(cleanPort)
            prefs.edit()
                .putString("direct_ollama", ollamaIn.text.toString().trim())
                .putString("direct_comfy", comfyIn.text.toString().trim())
                .putBoolean("use_standalone", false)
                .putString("host", cleanHost)
                .putString("port", cleanPort)
                .putString("mac", macIn.text.toString().trim())
                .putString("broadcast", bcastIn.text.toString().trim().ifEmpty { "255.255.255.255" })
                .putString("wol_relay_url", relayIn.text.toString().trim())
                .putString("pin", pinIn.text.toString().trim())
                .apply()
            toggleSettings(false)
            autoConnect(openSetupOnMiss = false)
        }

        btnRow.addView(closeBtn)
        btnRow.addView(saveBtn)
        footer.addView(divider)
        footer.addView(btnRow)
        scroll.addView(form)

        sheetCard.addView(handle)
        sheetCard.addView(title)
        sheetCard.addView(sub)
        sheetCard.addView(scroll)
        sheetCard.addView(footer)
        scrim.addView(sheetCard)
        return scrim
    }

    private fun buildWolConfirmSheet(): FrameLayout {
        val scrim = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#B8000000"))
            visibility = View.GONE
            alpha = 0f
            setOnClickListener { toggleWolConfirm(false) }
        }
        wolCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                cornerRadii = floatArrayOf(
                    dp(26).toFloat(), dp(26).toFloat(),
                    dp(26).toFloat(), dp(26).toFloat(),
                    0f, 0f, 0f, 0f
                )
                setColor(cSurface)
                setStroke(dp(1), cBorder)
            }
            isClickable = true
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM
            )
            translationY = dp(420).toFloat()
        }
        val handle = View(this).apply {
            background = rounded(Color.parseColor("#44FFFFFF"), 99)
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                bottomMargin = dp(16)
            }
        }
        val title = TextView(this).apply {
            text = "PC appears offline"
            textSize = 19f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(cText)
            setPadding(0, 0, 0, dp(6))
        }
        wolReasonText = TextView(this).apply {
            text = "Send a Wake-on-LAN packet to boot your host PC and start Atelier AI, Ollama, and ComfyUI?"
            textSize = 13.5f
            setTextColor(cMuted)
            setLineSpacing(dp(4).toFloat(), 1f)
            setPadding(0, 0, 0, dp(20))
        }
        val sendBtn = TextView(this).apply {
            text = "⚡  Send Wake-on-LAN Packet"
            textSize = 14.5f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(Color.parseColor("#18110C"))
            gravity = Gravity.CENTER
            background = rounded(cAccent, 14)
            setPadding(0, dp(14), 0, dp(14))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(10) }
        }
        makeTactile(sendBtn) {
            toggleWolConfirm(false)
            wakeAndConnect()
        }
        val cancelBtn = TextView(this).apply {
            text = "Not Now"
            textSize = 13.5f
            setTextColor(cMuted)
            gravity = Gravity.CENTER
            background = rounded(cElevated, 14, cBorder, 1)
            setPadding(0, dp(12), 0, dp(12))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            )
        }
        makeTactile(cancelBtn) { toggleWolConfirm(false) }

        wolCard.addView(handle)
        wolCard.addView(title)
        wolCard.addView(wolReasonText)
        wolCard.addView(sendBtn)
        wolCard.addView(cancelBtn)
        scrim.addView(wolCard)
        return scrim
    }

    private fun launchStandalone() {
        runOnUiThread {
            pageHadError = false
            activeBaseUrl = "file:///android_asset"
            currentWebUrl = "file:///android_asset/standalone.html"
            webView.settings.allowFileAccess = true
            webView.loadUrl("file:///android_asset/standalone.html")
            setStatus("STANDALONE", cGood)
            showLiveView()
        }
    }

    private fun toggleWolConfirm(open: Boolean, detail: String = "") {
        runOnUiThread {
            wolSheetVisible = open
            if (open) {
                val base = "Send a Wake-on-LAN packet to boot your host PC and start Atelier AI, Ollama, and ComfyUI?"
                wolReasonText.text = if (detail.isNotBlank()) "$detail\n\n$base" else base
                wolScrim.visibility = View.VISIBLE
                wolScrim.animate().alpha(1f).setDuration(180).start()
                wolCard.animate().translationY(0f).setDuration(250).setInterpolator(DecelerateInterpolator()).start()
            } else {
                wolScrim.animate().alpha(0f).setDuration(180).withEndAction { wolScrim.visibility = View.GONE }.start()
                wolCard.animate().translationY(dp(420).toFloat()).setDuration(220).start()
            }
        }
    }

    private fun toggleSettings(open: Boolean) {
        sheetVisible = open
        if (open) {
            sheetScrim.visibility = View.VISIBLE
            sheetScrim.animate().alpha(1f).setDuration(180).start()
            sheetCard.animate().translationY(0f).setDuration(280).setInterpolator(DecelerateInterpolator()).start()
        } else {
            sheetScrim.animate().alpha(0f).setDuration(180).withEndAction { sheetScrim.visibility = View.GONE }.start()
            sheetCard.animate().translationY(dp(860).toFloat()).setDuration(220).start()
        }
    }

    private fun startHaloAnimation() {
        val sx = PropertyValuesHolder.ofFloat(View.SCALE_X, 0.90f, 1.16f)
        val sy = PropertyValuesHolder.ofFloat(View.SCALE_Y, 0.90f, 1.16f)
        val al = PropertyValuesHolder.ofFloat(View.ALPHA, 0.50f, 1.0f)
        haloAnim = ObjectAnimator.ofPropertyValuesHolder(haloView, sx, sy, al).apply {
            duration = 2600
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.REVERSE
            interpolator = AccelerateDecelerateInterpolator()
            start()
        }
        val rsx = PropertyValuesHolder.ofFloat(View.SCALE_X, 0.95f, 1.10f)
        val rsy = PropertyValuesHolder.ofFloat(View.SCALE_Y, 0.95f, 1.10f)
        val ral = PropertyValuesHolder.ofFloat(View.ALPHA, 0.28f, 0.85f)
        ringAnim = ObjectAnimator.ofPropertyValuesHolder(ringView, rsx, rsy, ral).apply {
            duration = 3200
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.REVERSE
            interpolator = AccelerateDecelerateInterpolator()
            start()
        }
    }

    private fun setStatus(text: String, color: Int) {
        runOnUiThread {
            statusLabel.text = text
            statusDot.background = rounded(color, 99)
            val pulse = text == "CONNECTING" || text == "WAKING PC" || text == "STARTING AI"
            if (pulse) {
                if (dotAnim == null) {
                    dotAnim = ObjectAnimator.ofFloat(statusDot, View.ALPHA, 1f, 0.3f).apply {
                        duration = 650
                        repeatCount = ValueAnimator.INFINITE
                        repeatMode = ValueAnimator.REVERSE
                        start()
                    }
                }
            } else {
                dotAnim?.cancel()
                dotAnim = null
                statusDot.alpha = 1f
            }
        }
    }

    private fun showStandby(subtitle: String) {
        runOnUiThread {
            topBar.visibility = View.VISIBLE
            standbySubtitle.text = subtitle
            standbyView.visibility = View.VISIBLE
            standbyView.animate().alpha(1f).setDuration(240).start()
            webView.animate().alpha(0f).setDuration(200).withEndAction { webView.visibility = View.GONE }.start()
        }
    }

    private fun showLiveView() {
        runOnUiThread {
            // Collapse native top bar once inside the full responsive Studio (eliminates double header clutter)
            topBar.visibility = View.GONE
            webView.visibility = View.VISIBLE
            webView.animate().alpha(1f).setDuration(300).start()
            standbyView.animate().alpha(0f).setDuration(200).withEndAction { standbyView.visibility = View.GONE }.start()
        }
    }

    private fun parseHostPort(rawHost: String, rawPort: String): Pair<String, String> {
        var h = rawHost.trim()
            .removePrefix("http://")
            .removePrefix("https://")
            .substringBefore("/")
            .trim()
        var p = rawPort.trim().ifEmpty { "8765" }
        if (h.contains(":") && !h.startsWith("[")) {
            val parts = h.split(":", limit = 2)
            h = parts[0].trim()
            val parsedPort = parts[1].trim()
            if (parsedPort.toIntOrNull() != null) p = parsedPort
        }
        return h to p
    }

    private fun formatBaseUrl(host: String, port: String): String {
        val (h, p) = parseHostPort(host, port)
        return "http://$h:$p"
    }

    private fun savedPort(): String = (prefs.getString("port", "8765") ?: "8765").trim().ifEmpty { "8765" }

    private fun loadStudioUrl(base: String) {
        activeBaseUrl = base
        pageHadError = false
        runOnUiThread { webView.loadUrl("$base/mobile?native=1") }
    }

    private fun collectBroadcastTargets(): List<InetAddress> {
        val targets = LinkedHashSet<String>()
        targets.add("255.255.255.255")
        val saved = (prefs.getString("broadcast", "") ?: "").trim()
        if (saved.isNotEmpty()) targets.add(saved)
        try {
            val ifaces = NetworkInterface.getNetworkInterfaces()
            while (ifaces != null && ifaces.hasMoreElements()) {
                val iface = ifaces.nextElement()
                if (!iface.isUp || iface.isLoopback) continue
                for (ia in iface.interfaceAddresses) {
                    val b = ia.broadcast
                    if (b is Inet4Address) targets.add(b.hostAddress ?: "")
                }
            }
        } catch (_: Exception) {}
        return targets.filter { it.isNotBlank() }.mapNotNull {
            try { InetAddress.getByName(it) } catch (_: Exception) { null }
        }
    }

    /** Zero-config home Wi-Fi discovery via UDP broadcast to port 8766. */
    private fun discoverLanServer(): Pair<String, Int>? {
        val magic = "IBRAHIMS_STUDIO_DISCOVER".toByteArray(Charsets.UTF_8)
        return try {
            DatagramSocket().use { sock ->
                sock.broadcast = true
                sock.soTimeout = 900
                for (addr in collectBroadcastTargets()) {
                    try {
                        sock.send(DatagramPacket(magic, magic.size, addr, 8766))
                    } catch (_: Exception) {}
                }
                val buf = ByteArray(2048)
                val resp = DatagramPacket(buf, buf.size)
                sock.receive(resp)
                val text = String(resp.data, 0, resp.length, Charsets.UTF_8)
                val json = JSONObject(text)
                if (json.optString("app") == "ibrahims-studio") {
                    val discoveredPort = json.optInt("port", 8765)
                    val candidates = LinkedHashSet<String>()
                    resp.address?.hostAddress?.takeIf { it.isNotBlank() }?.let { candidates.add(it) }
                    json.optString("host").takeIf { it.isNotBlank() }?.let { candidates.add(it) }
                    val arr = json.optJSONArray("hosts")
                    if (arr != null) {
                        for (i in 0 until arr.length()) {
                            arr.optString(i).takeIf { it.isNotBlank() }?.let { candidates.add(it) }
                        }
                    }
                    for (cand in candidates) {
                        val url = formatBaseUrl(cand, discoveredPort.toString())
                        if (ping(url, 700) is PingResult.Ok) return cand to discoveredPort
                    }
                    val first = candidates.firstOrNull()
                    if (first != null) return first to discoveredPort
                }
                null
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun autoConnect(openSetupOnMiss: Boolean, askWolIfOffline: Boolean = false) {
        setStatus("CHECKING PC", cWarn)
        val port = savedPort()
        val savedLan = (prefs.getString("lan_host", "") ?: "").trim()
        val savedRemote = (prefs.getString("host", "") ?: "").trim()
        thread {
            var lastReason = ""

            // 1. Fast probe last known home Wi-Fi IP
            if (savedLan.isNotBlank()) {
                val url = formatBaseUrl(savedLan, port)
                when (val r = ping(url, 800)) {
                    is PingResult.Ok -> { loadStudioUrl(url); return@thread }
                    is PingResult.Fail -> lastReason = r.reason
                }
            }

            // 2. UDP Auto-discovery on home Wi-Fi (works with ZERO manual setup!)
            setStatus("SCANNING", cWarn)
            val found = discoverLanServer()
            if (found != null) {
                val (lanHost, lanPort) = found
                prefs.edit().putString("lan_host", lanHost).putString("port", lanPort.toString()).apply()
                val url = formatBaseUrl(lanHost, lanPort.toString())
                when (val r = ping(url, 1500)) {
                    is PingResult.Ok -> { loadStudioUrl(url); return@thread }
                    is PingResult.Fail -> lastReason = "Found PC at $lanHost:$lanPort, but ${r.reason}"
                }
            }

            // 3. Fallback to saved WireGuard / LAN / manual IP
            if (savedRemote.isNotBlank()) {
                val url = formatBaseUrl(savedRemote, port)
                when (val r = ping(url, 2500)) {
                    is PingResult.Ok -> { loadStudioUrl(url); return@thread }
                    is PingResult.Fail -> lastReason = "$savedRemote:$port — ${r.reason}"
                }
            }

            val msg = when {
                lastReason.isNotBlank() -> lastReason
                savedRemote.isBlank() ->
                    "No server found on local network.\nUse Standalone Mode (direct Ollama + ComfyUI), or enter any server IP/VPN URL in Settings."
                else ->
                    "Server unreachable at $savedRemote:$port.\nCheck network/VPN, Firewall, or switch to Standalone Mode."
            }
            showStandby(msg)
            setStatus("OFFLINE", cBad)
            if (askWolIfOffline) {
                toggleWolConfirm(true, msg)
            } else if (openSetupOnMiss) {
                runOnUiThread { toggleSettings(true) }
            }
        }
    }

    private fun postWolRelay(relayUrl: String, mac: String, broadcast: String): Boolean {
        return try {
            val parsed = URL(relayUrl)
            if (parsed.protocol != "http" && parsed.protocol != "https") return false
            val pin = (prefs.getString("pin", "") ?: "").trim()
            val c = parsed.openConnection() as HttpURLConnection
            c.instanceFollowRedirects = false
            c.requestMethod = "POST"
            c.connectTimeout = 3500
            c.readTimeout = 3500
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json")
            if (pin.isNotBlank()) c.setRequestProperty("X-Studio-Pin", pin)
            val payload = JSONObject().put("mac", mac).put("broadcast", broadcast).toString().toByteArray(Charsets.UTF_8)
            c.outputStream.use { it.write(payload) }
            val ok = c.responseCode in 200..299
            c.disconnect()
            ok
        } catch (_: Exception) { false }
    }

    private fun wakeAndConnect() {
        val rawMac = (prefs.getString("mac", "") ?: "").trim()
        val mac = rawMac.replace(Regex("[^0-9a-fA-F]"), "")
        val broadcast = (prefs.getString("broadcast", "255.255.255.255") ?: "255.255.255.255").trim()
        val relayUrl = (prefs.getString("wol_relay_url", "") ?: "").trim()
        val wolPort = (prefs.getString("wol_port", "9") ?: "9").toIntOrNull() ?: 9
        if (mac.length != 12 && relayUrl.isBlank()) {
            Toast.makeText(this, "Enter your PC's MAC address (or Pi 5 relay URL) first", Toast.LENGTH_SHORT).show()
            toggleSettings(true)
            return
        }
        setStatus("WAKING PC", cWarn)
        standbySubtitle.text = "Sending Wake-on-LAN signal…\nWaiting for your host PC to boot & start Atelier AI."
        thread {
            try {
                var sentVia = ArrayList<String>()
                if (relayUrl.isNotBlank() && postWolRelay(relayUrl, rawMac, broadcast)) {
                    sentVia.add("Pi 5 relay")
                }
                if (mac.length == 12) {
                    val macBytes = ByteArray(6) { i -> mac.substring(i * 2, i * 2 + 2).toInt(16).toByte() }
                    val packet = ByteArray(6 + 16 * 6)
                    for (i in 0..5) packet[i] = 0xFF.toByte()
                    for (i in 1..16) System.arraycopy(macBytes, 0, packet, i * 6, 6)
                    DatagramSocket().use { sock ->
                        sock.broadcast = true
                        sock.send(DatagramPacket(packet, packet.size, InetAddress.getByName(broadcast), wolPort))
                    }
                    sentVia.add("LAN broadcast")
                }
                runOnUiThread {
                    val viaText = if (sentVia.isNotEmpty()) sentVia.joinToString(" + ") else "WoL"
                    standbySubtitle.text = "Wake packet sent ($viaText).\nWaiting for Atelier AI to come online…"
                }
                val port = savedPort()
                val savedRemote = (prefs.getString("host", "") ?: "").trim()
                val savedLan = (prefs.getString("lan_host", "") ?: "").trim()
                var onlineBase: String? = null
                for (i in 0 until 55) {
                    Thread.sleep(2000)
                    val found = discoverLanServer()
                    if (found != null) {
                        val candidate = formatBaseUrl(found.first, found.second.toString())
                        if (ping(candidate, 1200) is PingResult.Ok) {
                            prefs.edit().putString("lan_host", found.first).apply()
                            onlineBase = candidate; break
                        }
                    }
                    for (h in listOf(savedLan, savedRemote).filter { it.isNotBlank() }.distinct()) {
                        val candidate = formatBaseUrl(h, port)
                        if (ping(candidate, 1200) is PingResult.Ok) { onlineBase = candidate; break }
                    }
                    if (onlineBase != null) break
                }
                if (onlineBase != null) {
                    setStatus("STARTING AI", cWarn)
                    postEngineStart(onlineBase, "/api/ollama/start")
                    postEngineStart(onlineBase, "/api/comfyui/start")
                    loadStudioUrl(onlineBase)
                } else {
                    showStandby("PC didn't respond within 110s.\nCheck BIOS WoL, headless auto-start task, or Pi 5 relay URL.")
                    setStatus("TIMEOUT", cBad)
                }
            } catch (e: Exception) {
                showStandby("WoL error: ${e.message}")
                setStatus("ERROR", cBad)
            }
        }
    }

    private fun ping(baseUrl: String, timeoutMs: Int = 1500): PingResult = try {
        val pin = (prefs.getString("pin", "") ?: "").trim()
        val c = URL("$baseUrl/api/health").openConnection() as HttpURLConnection
        c.instanceFollowRedirects = false
        c.connectTimeout = timeoutMs
        c.readTimeout = timeoutMs
        c.requestMethod = "GET"
        if (pin.isNotBlank()) c.setRequestProperty("X-Studio-Pin", pin)
        val code = c.responseCode
        val body = try {
            (if (code in 200..299) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
        } catch (_: Exception) { "" }
        c.disconnect()
        when (code) {
            in 200..299 -> {
                val json = try { JSONObject(body) } catch (_: Exception) { null }
                PingResult.Ok(
                    pinRequired = json?.optBoolean("pin_required", false) ?: false,
                    remoteMode = json?.optBoolean("remote_mode", false) ?: false
                )
            }
            401 -> PingResult.Fail("Wrong or missing Remote PIN (401).", 401)
            403 -> PingResult.Fail("Remote Mode is off on server (403). Enable it in Settings or use Standalone Mode.", 403)
            else -> PingResult.Fail("Unexpected server response (HTTP $code).", code)
        }
    } catch (_: ConnectException) {
        PingResult.Fail("Connection refused — check server or use Standalone Mode.")
    } catch (_: SocketTimeoutException) {
        PingResult.Fail("Timed out — check host, Firewall, or VPN connection.")
    } catch (e: Exception) {
        PingResult.Fail(e.message ?: "Network error")
    }

    private fun postEngineStart(baseUrl: String, path: String) {
        try {
            val pin = (prefs.getString("pin", "") ?: "").trim()
            val c = URL("$baseUrl$path").openConnection() as HttpURLConnection
            c.instanceFollowRedirects = false
            c.requestMethod = "POST"
            c.connectTimeout = 3000
            if (pin.isNotBlank()) c.setRequestProperty("X-Studio-Pin", pin)
            c.outputStream.use { it.write(ByteArray(0)) }
            c.responseCode
            c.disconnect()
        } catch (_: Exception) {}
    }

    override fun onDestroy() {
        haloAnim?.cancel()
        ringAnim?.cancel()
        dotAnim?.cancel()
        super.onDestroy()
    }
}
