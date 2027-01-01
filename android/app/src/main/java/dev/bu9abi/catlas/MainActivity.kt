package dev.bu9abi.catlas

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.ActivityOptions
import android.app.AlertDialog
import android.app.PictureInPictureParams
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.media.projection.MediaProjectionConfig
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.provider.OpenableColumns
import android.provider.Settings
import android.util.DisplayMetrics
import android.util.Log
import android.util.Rational
import android.view.Display
import android.webkit.JavascriptInterface
import android.webkit.MimeTypeMap
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import org.json.JSONArray
import java.io.ByteArrayInputStream
import java.io.File
import kotlin.concurrent.thread

/**
 * The one screen of the app: a WebView with the PC app's own page in it (ultimap/web), which talks to the PC app's own
 * Python code through Host.
 *
 * While the game is followed, leaving this screen makes it a small window over the game (picture-in-picture). On a
 * device with two screens it can sit on the one the game isn't on.
 */
class MainActivity : Activity() {
    lateinit var web: WebView
    private var started = false
    private var own = false  // we opened another screen ourselves: no reason to float
    private var ready = false  // the page is up and Python listens
    private var link: String? = null  // a PC's QR code opened us, and Python doesn't know yet
    private var what = ""  // what the file being picked is for
    private var after: (() -> Unit)? = null  // what goes on once the person is back from Android's settings
    private val roots by lazy { listOf(filesDir, cacheDir).map { it.canonicalPath + File.separator } }
    private var floatsAt = "[]"  // where the small window over the game is, as the Python side was last told
    private var looked = ""  // where it was at the last look
    private val look = Runnable { floatAt() }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.useWideViewPort = true  // the page's own viewport line counts: as wide as the screen, and never zoomed
        web.settings.allowFileAccess = false  // the page gets the app's files through serve(), and no others
        web.settings.allowContentAccess = false
        if (Build.VERSION.SDK_INT in 29..32) @Suppress("DEPRECATION") web.settings.forceDark = WebSettings.FORCE_DARK_OFF  // it has a dark look of its own
        web.setBackgroundColor(0)  // the window's colour until the page has drawn
        web.webViewClient = Client()
        web.addJavascriptInterface(Bridge(), "CatlasHost")
        setContentView(web)
        Host.activity = this
        Host.start(this)
        Host.url?.let { web.loadUrl(it) }  // Python is up already: Android made this screen anew
        if (state == null) pair(intent)
        floats()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        pair(intent)
    }

    /** The QR code of Catlas on a PC asks for this phone's map. Not again when Android brings us back with that same intent. */
    private fun pair(intent: Intent) {
        if (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0) link = intent.dataString ?: link
        if (ready) link?.let { link = null; Host.event("pair", JSONArray().put(it).toString()) }
    }

    override fun onStart() {
        super.onStart()
        started = true
        shown()
    }

    override fun onResume() {
        super.onResume()
        own = false
        floats()
    }

    override fun onStop() {
        super.onStop()
        started = false
        if (isInPictureInPictureMode) Host.floatClosed = SystemClock.elapsedRealtime()
        shown()
    }

    override fun onDestroy() {
        web.removeCallbacks(look)
        if (Host.activity === this) Host.activity = null
        web.destroy()
        super.onDestroy()
    }

    override fun onConfigurationChanged(config: Configuration) {
        super.onConfigurationChanged(config)
        Host.event("night", "[${Host.night()}]")
        floats()  // it may be on the other screen now
        shown()
    }

    override fun onMultiWindowModeChanged(multi: Boolean, config: Configuration) {
        super.onMultiWindowModeChanged(multi, config)
        shown()
    }

    override fun onPictureInPictureModeChanged(pip: Boolean, config: Configuration) {
        super.onPictureInPictureModeChanged(pip, config)
        small(pip)
        floatAt()
        if (!pip && !started) Host.floatClosed = SystemClock.elapsedRealtime()  // closed, not opened to full size
        shown()
    }

    /** Tells the Python side whether the page can be seen, and whether it is over the game's screen: droid.on_shown(). */
    private fun shown() {
        val how = when {
            !started -> "gone"
            isInPictureInPictureMode || isInMultiWindowMode || screen() != Display.DEFAULT_DISPLAY -> "beside"
            else -> "full"
        }
        Log.d(TAG, "shown $how on screen ${screen()}")
        Host.event("shown", "[\"$how\"]")
    }

    /** Where the small window is on the game's screen: droid.on_float(). Android tells nobody when a finger moves it,
     *  so it is looked up twice a second while it floats. On the game's minimap it would be read in the minimap's place.
     *  On its way in the window is still as wide as the screen, minimap and all: that is no place yet, and a place
     *  counts once two looks agree. */
    @Suppress("DEPRECATION")
    private fun floatAt() {
        web.removeCallbacks(look)
        val at = IntArray(2).also { web.getLocationOnScreen(it) }
        val all = DisplayMetrics().also { windowManager.defaultDisplay.getRealMetrics(it) }
        val placed = isInPictureInPictureMode && web.width < all.widthPixels
        val now = if (placed) "[${at[0]},${at[1]},${web.width},${web.height},${all.widthPixels},${all.heightPixels}]" else "[]"
        if (now != floatsAt && (now == "[]" || now == looked)) {
            floatsAt = now
            Log.d(TAG, "float $now")
            Host.event("float", now)
        }
        looked = now
        if (isInPictureInPictureMode) web.postDelayed(look, 500)
    }

    /** The page lays itself out as the small window over the game, or as the whole screen again. */
    private fun small(pip: Boolean) = web.evaluateJavascript("window.ANDROID && ANDROID.pip && ANDROID.pip($pip)", null)

    /** The screen this is on. The game must be on the device's first one: Android lets an app read only that. */
    @Suppress("DEPRECATION")
    fun screen(): Int = windowManager.defaultDisplay.displayId

    // ---------- the page ----------
    private inner class Bridge {
        @JavascriptInterface
        fun call(name: String, args: String) {
            Host.call(name, args)
            if (name == "ready") runOnUiThread {
                shown()  // Python may have come up after this screen did
                ready = true
                pair(Intent())
                if (isInPictureInPictureMode) small(true)  // a page loaded anew doesn't know
            }
        }
    }

    private inner class Client : WebViewClient() {
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? = serve(request.url)

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (request.url.host == Host.SITE) return false
            Host.openLink(request.url.toString())  // the page stays ours: everything else opens in the browser
            return true
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            Log.w(TAG, "the page's process is gone (crashed: ${detail.didCrash()}): a new screen")
            recreate()
            return true
        }
    }

    /** The app's own files for the page, at https://SITE/fs/<path>. Only from the app's own folders. Null: not ours. */
    private fun serve(url: Uri): WebResourceResponse? {
        if (url.host != Host.SITE) return null
        try {
            val path = url.path.orEmpty()
            val file = File(path.removePrefix("/fs")).canonicalFile
            if (path.startsWith("/fs/") && roots.any { file.path.startsWith(it) } && file.isFile) {
                val ext = file.extension.lowercase()
                val type = TYPES[ext] ?: MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "application/octet-stream"
                return WebResourceResponse(type, if (ext in TEXT) "utf-8" else null, file.inputStream())
            }
        } catch (e: java.io.IOException) {  // gone in between, or a path Android can't make sense of
            Log.w(TAG, "$url", e)
        }
        return WebResourceResponse("text/plain", "utf-8", 404, "Not Found", emptyMap(), ByteArrayInputStream(ByteArray(0)))
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        web.evaluateJavascript("!!(window.ANDROID && ANDROID.back && ANDROID.back())") {
            if (it != "true" && !float()) moveTaskToBack(true)  // nothing to go back from in the page: leave, as Home does
        }
    }

    // ---------- the map over the game ----------
    private fun params() = PictureInPictureParams.Builder().setAspectRatio(Rational(1, 1)).apply {
        if (Build.VERSION.SDK_INT >= 31) {
            setAutoEnterEnabled(Host.floats && !own && screen() == Display.DEFAULT_DISPLAY)
            setSeamlessResizeEnabled(false)
        }
    }.build()

    /** Host.floats changed, or whether we are leaving for a screen we opened ourselves. */
    fun floats() {
        try {
            setPictureInPictureParams(params())
        } catch (e: RuntimeException) {  // a device without picture-in-picture
            Log.w(TAG, "picture-in-picture", e)
        }
    }

    private fun float(): Boolean {
        if (!Host.floats || isInPictureInPictureMode || screen() != Display.DEFAULT_DISPLAY) return false
        return try {
            enterPictureInPictureMode(params())
        } catch (e: RuntimeException) {
            Log.w(TAG, "picture-in-picture", e)
            false
        }
    }

    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        if (!own) float()
    }

    /** To the other screen, see Host.otherScreen(). Android moves the screen that is there instead of making a second. */
    fun moveTo(display: Int): Boolean = try {
        own = true
        floats()
        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            ActivityOptions.makeBasic().setLaunchDisplayId(display).toBundle())
        true
    } catch (e: RuntimeException) {
        Log.w(TAG, "the other screen", e)
        false
    }

    // ---------- Android's own screens: they answer in onActivityResult ----------
    fun leave(intent: Intent, request: Int = 0) {
        own = true
        floats()  // or newer Androids make the small window by themselves
        try {
            startActivityForResult(intent, request)
        } catch (e: RuntimeException) {  // no app for it
            Log.w(TAG, "$intent", e)
            onActivityResult(request, RESULT_CANCELED, null)
        }
    }

    /** The badge over the game needs the person's yes in Android's settings. Start asks once: tracking works without.
     *  Switching a mode on that shows something there asks each time, see Host.askOverlay. */
    fun askOverlay(text: String, yes: String, no: String, then: () -> Unit) {
        if (Settings.canDrawOverlays(this) || Host.overlayAsked) return then()
        Host.overlayAsked = true
        AlertDialog.Builder(this).setMessage(text)
            .setPositiveButton(yes) { _, _ ->
                after = then
                leave(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")), OVERLAY)
            }
            .setNegativeButton(no) { _, _ -> then() }
            .setOnCancelListener { then() }
            .show()
    }

    /** Start was pressed: Android asks the person whether Catlas may see the screen. Every time, that is Android's rule. */
    fun askScreen(overlay: Boolean, text: String, yes: String, no: String) {
        val ask = {
            val manager = service<MediaProjectionManager>()
            leave(if (Build.VERSION.SDK_INT >= 34) manager.createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay())
                  else manager.createScreenCaptureIntent(), SCREEN)
        }
        // Android 13 and later show the notification, with its Stop button, only after a yes. Asked once: tracking works without
        val notify = {
            if (Build.VERSION.SDK_INT >= 33 && !Host.notifyAsked && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                Host.notifyAsked = true
                after = ask
                own = true
                floats()
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), NOTIFY)
            } else ask()
        }
        if (overlay) askOverlay(text, yes, no, notify) else notify()
    }

    override fun onRequestPermissionsResult(request: Int, permissions: Array<String>, results: IntArray) {
        if (request == NOTIFY) after.also { after = null }?.invoke()
    }

    fun saveAs(what: String, name: String, mime: String) {
        this.what = what
        leave(Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(mime).putExtra(Intent.EXTRA_TITLE, name), SAVE)
    }

    fun pick(what: String, many: Boolean) {
        this.what = what
        leave(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, many), OPEN)
    }

    fun askText(what: String, title: String, prompt: String) {
        val box = EditText(this).apply { setSingleLine(); hint = prompt }
        val pad = (20 * resources.displayMetrics.density).toInt()
        AlertDialog.Builder(this).setTitle(title)
            .setView(FrameLayout(this).apply { setPadding(pad, pad / 2, pad, 0); addView(box) })
            .setPositiveButton(android.R.string.ok) { _, _ -> Host.event("text", JSONArray().put(what).put(box.text.toString().trim()).toString()) }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    /** A question with a yes and a no. Yes is the event, no is nothing. */
    fun ask(event: String, text: String, yes: String, no: String) {
        AlertDialog.Builder(this).setMessage(text)
            .setPositiveButton(yes) { _, _ -> Host.event(event, "[]") }
            .setNegativeButton(no, null)
            .show()
    }

    override fun onActivityResult(request: Int, result: Int, data: Intent?) {
        val ok = result == RESULT_OK && data != null
        when (request) {
            OVERLAY -> after.also { after = null }?.invoke()
            SCREEN -> if (ok) TrackService.start(this, result, data!!) else Host.event("screen", "[false]")
            SAVE -> data?.data?.takeIf { ok }?.let { Host.event("created", JSONArray().put(what).put(it.toString()).put(name(it)).toString()) }
            OPEN -> if (ok) opened(what, data!!)
        }
    }

    private fun name(uri: Uri): String = try {
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) it.getString(0) else null }
    } catch (e: RuntimeException) {
        null
    } ?: uri.lastPathSegment ?: "file"

    /** The person picked files: copies them into the app's own folder, where Python can read them, under their names. */
    private fun opened(what: String, data: Intent) {
        val clip = data.clipData
        val uris = if (clip != null) (0 until clip.itemCount).map { clip.getItemAt(it).uri } else listOfNotNull(data.data)
        thread {
            val dir = File(cacheDir, "picked").apply { deleteRecursively(); mkdirs() }
            val paths = JSONArray()
            for ((i, uri) in uris.withIndex()) try {
                val to = File(dir, "$i-" + File(name(uri)).name)  // the name alone: never a path out of the folder
                contentResolver.openInputStream(uri)!!.use { from -> to.outputStream().use { from.copyTo(it) } }
                paths.put(to.path)
            } catch (e: Exception) {
                Log.w(TAG, "could not read $uri", e)
            }
            Host.event("opened", JSONArray().put(what).put(paths).toString())
        }
    }

    private companion object {
        const val OVERLAY = 1
        const val SCREEN = 2
        const val SAVE = 3
        const val OPEN = 4
        const val NOTIFY = 5
        val TEXT = setOf("html", "js", "css", "json", "svg", "txt")
        val TYPES = mapOf("html" to "text/html", "js" to "text/javascript", "css" to "text/css", "json" to "application/json",
            "svg" to "image/svg+xml", "png" to "image/png", "jpg" to "image/jpeg", "jpeg" to "image/jpeg", "webp" to "image/webp",
            "ico" to "image/x-icon", "mp4" to "video/mp4")
    }
}
