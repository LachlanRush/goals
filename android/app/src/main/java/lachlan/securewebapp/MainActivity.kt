package lachlan.securewebapp

import android.Manifest
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.security.KeyChain
import android.text.Html
import android.webkit.ClientCertRequest
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import java.util.concurrent.Executors

/**
 * One web app in its own Android app, signed in with the phone's client certificate.
 *
 * The first time a server asks for a certificate, Android's picker asks which one to use; the choice
 * (only its alias, never the key) is saved, and every later request is answered with it silently.
 * The private key stays in Android's key store; this app only gets to use it.
 */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private val prefs by lazy { getSharedPreferences("tls", MODE_PRIVATE) }
    private val io = Executors.newSingleThreadExecutor()
    private val start = Uri.parse(BuildConfig.START_URL)

    // Requests waiting while the certificate picker is open (a page opens several connections at once).
    private val waiting = mutableListOf<ClientCertRequest>()
    private var picking = false
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var lastUrl: String = BuildConfig.START_URL

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        web = WebView(this)
        web.setBackgroundColor(getColor(R.color.app_background))
        setContentView(web)
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            allowFileAccess = false
            allowContentAccess = false
        }
        CookieManager.getInstance().setAcceptCookie(true)
        web.webViewClient = Client()
        web.webChromeClient = Chrome()
        web.setDownloadListener { url, _, _, _, _ -> openOutside(Uri.parse(url)) }
        web.addJavascriptInterface(Bridge(), "GoalsApp")
        Reminders.keepInSync(this)
        if (saved == null || web.restoreState(saved) == null) web.loadUrl(asked(intent) ?: BuildConfig.START_URL)
    }

    // ---- reminders (Reminders.kt) ----

    /** A tapped reminder, with the app already open. */
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        asked(intent)?.let { web.loadUrl(it) }
    }

    /** The page a reminder opens: a path on this app's own site, nothing else. */
    private fun asked(intent: Intent): String? = intent.getStringExtra(PATH)?.takeIf { it.startsWith("/") }
        ?.let { BuildConfig.START_URL.trimEnd('/') + it }?.takeIf { inApp(Uri.parse(it)) }

    /** What the pages can call: nothing goes in or out, they only say when to fetch the reminders again. */
    private inner class Bridge {
        @JavascriptInterface
        fun sync() = Reminders.sync(this@MainActivity)

        /** The day plan changed: the moment to ask to show notifications. */
        @JavascriptInterface
        fun planned() {
            sync()
            runOnUiThread { if (!Reminders.allowed(this@MainActivity)) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), NOTIFY) }
        }
    }

    override fun onSaveInstanceState(out: Bundle) {
        super.onSaveInstanceState(out)
        web.saveState(out)
    }

    override fun onPause() {
        super.onPause()
        CookieManager.getInstance().flush()
    }

    @Deprecated("Activity back handling; fine on targetSdk 34")
    override fun onBackPressed() {
        @Suppress("DEPRECATION")
        if (web.canGoBack()) web.goBack() else super.onBackPressed()
    }

    // ---- client certificate ----

    private fun onCertRequest(request: ClientCertRequest) {
        val alias = prefs.getString(ALIAS, null)
        if (alias != null) {
            io.execute { if (!answer(request, alias)) runOnUiThread { forget(); pick(request) } }
        } else pick(request)
    }

    /** Answers with the saved certificate; false if it's gone (removed from the phone, or access withdrawn). */
    private fun answer(request: ClientCertRequest, alias: String): Boolean = try {
        val key = KeyChain.getPrivateKey(this, alias)
        val chain = KeyChain.getCertificateChain(this, alias)
        if (key != null && chain != null) { request.proceed(key, chain); true } else false
    } catch (e: Exception) {
        false
    }

    private fun pick(request: ClientCertRequest) {
        waiting += request
        if (picking) return
        picking = true
        KeyChain.choosePrivateKeyAlias(this, { alias ->
            runOnUiThread {
                picking = false
                val all = waiting.toList().also { waiting.clear() }
                if (alias == null) all.forEach { it.cancel() }
                else {
                    prefs.edit().putString(ALIAS, alias).apply()
                    io.execute { all.forEach { if (!answer(it, alias)) it.cancel() } }
                }
            }
        }, request.keyTypes, request.principals, request.host, request.port, prefs.getString(ALIAS, null))
    }

    private fun forget() {
        prefs.edit().remove(ALIAS).apply()
        WebView.clearClientCertPreferences(null)
    }

    // ---- pages ----

    private fun inApp(uri: Uri) = ours(uri)

    private fun openOutside(uri: Uri) {
        try { startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (_: ActivityNotFoundException) {}
    }

    private fun problem(title: String, text: String, reselect: Boolean) {
        val esc = { s: String -> Html.escapeHtml(s) }
        val again = if (reselect) """<p><a href="app-action://reselect">Choose the certificate again</a></p>""" else ""
        val html = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
            <style>body{font-family:sans-serif;padding:2rem 1.5rem;color:#888;background:transparent}a{color:#8ab4f8;font-size:1.1rem}</style><body>
            <h2 style="font-weight:500">${esc(title)}</h2><p>${esc(text)}</p>
            <p><a href="app-action://retry">Try again</a></p>$again</body>"""
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null)
    }

    private inner class Client : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val uri = request.url
            if (uri.scheme == "app-action") {
                if (uri.host == "reselect") forget()
                view.loadUrl(lastUrl)
                return true
            }
            if (inApp(uri)) return false
            openOutside(uri)
            return true
        }

        override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
            if (inApp(Uri.parse(url))) lastUrl = url
        }

        override fun onReceivedClientCertRequest(view: WebView, request: ClientCertRequest) = onCertRequest(request)

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) problem("Can't reach ${start.host}", error.description.toString(), reselect = false)
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
            // Cloudflare answers 403 when no valid certificate came with the request.
            if (request.isForMainFrame && response.statusCode == 403 && inApp(request.url))
                problem("Not let in", "The server didn't accept this phone's certificate.", reselect = true)
        }
    }

    private inner class Chrome : WebChromeClient() {
        override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
            fileCallback?.onReceiveValue(null)
            fileCallback = callback
            return try {
                @Suppress("DEPRECATION") startActivityForResult(params.createIntent(), FILES)
                true
            } catch (_: ActivityNotFoundException) {
                fileCallback = null
                false
            }
        }
    }

    @Deprecated("Activity result; fine on targetSdk 34")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode != FILES) {
            @Suppress("DEPRECATION") super.onActivityResult(requestCode, resultCode, data)
            return
        }
        val clip = data?.clipData
        val uris = when {
            resultCode != RESULT_OK -> null
            clip != null -> Array(clip.itemCount) { clip.getItemAt(it).uri }
            else -> WebChromeClient.FileChooserParams.parseResult(resultCode, data)
        }
        fileCallback?.onReceiveValue(uris)
        fileCallback = null
    }

    companion object {
        private const val ALIAS = "alias"
        private const val FILES = 1
        private const val NOTIFY = 2
        const val PATH = "path"

        private val hosts: Set<String> by lazy {
            (listOf(Uri.parse(BuildConfig.START_URL).host.orEmpty()) + BuildConfig.EXTRA_HOSTS.split(','))
                .map { it.trim().lowercase() }.filter { it.isNotEmpty() }.toSet()
        }

        fun ours(uri: Uri) = uri.scheme == "https" && uri.host?.lowercase() in hosts

        /** The saved certificate's alias. */
        fun certificate(c: Context): String? = c.getSharedPreferences("tls", MODE_PRIVATE).getString(ALIAS, null)
    }
}
