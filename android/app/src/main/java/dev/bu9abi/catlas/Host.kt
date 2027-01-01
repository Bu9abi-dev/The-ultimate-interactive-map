package dev.bu9abi.catlas

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.BitmapFactory
import android.hardware.display.DisplayManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.Display
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.Inet4Address
import java.net.NetworkInterface
import java.nio.ByteBuffer
import java.util.Locale
import java.util.concurrent.FutureTask
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

const val TAG = "Catlas"

/** One of Android's services. They are all there on a device that can run the app. */
inline fun <reified T : Any> Context.service(): T = getSystemService(T::class.java)!!

/** A picture of the screen's top left corner, where the game has its minimap: ultimap/droid.py reads these fields. */
class Frame(@JvmField val data: ByteArray, @JvmField val w: Int, @JvmField val h: Int, @JvmField val width: Int, @JvmField val height: Int)

/**
 * Android, for the PC app's own Python code: what ultimap/droid.py calls `host`. The app is one process with one Python
 * in it, which outlives the screen (MainActivity) while the game is followed.
 *
 * Python calls these from its own threads, so whatever touches the screen goes to the main thread first.
 */
object Host {
    const val SITE = "appassets.androidplatform.net"  // droid.SITE: the page's address for the app's own files
    private val main = Handler(Looper.getMainLooper())
    private lateinit var app: Context
    @Volatile private var droid: PyObject? = null

    @Volatile var activity: MainActivity? = null
    @Volatile var url: String? = null  // the page, for a screen that Android made anew
    @Volatile var floats = false  // leaving Catlas makes it a small window over the game, see MainActivity
    @Volatile var floatClosed = 0L  // when that window was last closed, see TrackService.onTaskRemoved
    @Volatile var note = ""  // the notification's words while the screen is read, in the app's language
    @Volatile var stop = ""
    var overlayAsked = false  // once per start is enough
    var notifyAsked = false

    fun start(context: Context) {
        if (::app.isInitialized) return
        app = context.applicationContext
        thread(name = "catlas-python") {
            if (!Python.isStarted()) Python.start(AndroidPlatform(app))
            val module = Python.getInstance().getModule("ultimap.droid")
            droid = module
            // runs for as long as the app does
            module.callAttr("main", this, app.filesDir.path, app.cacheDir.path, Locale.getDefault().toString(), BuildConfig.FLAVOR == "lite")
        }
    }

    /** The page calls a slot of the PC app's Bridge. */
    fun call(name: String, args: String) {
        droid?.callAttr("call", name, args)
    }

    /** Tells the Python side what happened: droid.EVENTS. Before Python is up there is nobody to tell. */
    fun event(name: String, args: String) {
        droid?.callAttr("event", name, args)
    }

    private fun ui(block: () -> Unit) {
        main.post(block)
    }

    /** For an answer from the main thread. Python has let go of its lock while it waits here. */
    private fun <T> onUi(otherwise: T, block: () -> T): T {
        if (Looper.myLooper() == Looper.getMainLooper()) return block()
        val task = FutureTask(block)
        main.post(task)
        return try {
            task.get(3, TimeUnit.SECONDS)
        } catch (e: Exception) {
            Log.w(TAG, "no answer from the main thread", e)
            otherwise
        }
    }

    // ---------- what droid.py calls ----------
    fun js(code: String) = ui { activity?.web?.evaluateJavascript(code, null) }

    /** False: there is no screen of ours to load it. The next one will, see MainActivity.onCreate. */
    fun load(url: String): Boolean {
        this.url = url
        val a = activity
        ui { a?.web?.loadUrl(url) }
        return a != null
    }

    fun night(): Boolean = app.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES

    fun device(): String = "Android ${Build.VERSION.RELEASE}, ${Build.MANUFACTURER} ${Build.MODEL}"

    fun openLink(url: String) {
        if (url.startsWith("https://") || url.startsWith("http://"))  // nothing else: the page could name any address
            ui { activity?.leave(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
    }

    fun clipboard(): String = try {
        val clip = app.service<ClipboardManager>().primaryClip
        if (clip != null && clip.itemCount > 0) clip.getItemAt(0).coerceToText(app).toString() else ""
    } catch (e: Exception) {
        Log.w(TAG, "clipboard", e)
        ""
    }

    fun askScreen(overlay: Boolean, text: String, yes: String, no: String, note: String, stop: String) {
        this.note = note
        this.stop = stop
        ui { activity?.askScreen(overlay, text, yes, no) ?: event("screen", "[false]") }
    }

    /** The person switched something on that shows over the game: asked each time, until Android allows it. (Start asks once.) */
    fun askOverlay(text: String, yes: String, no: String) = ui {
        overlayAsked = false
        activity?.askOverlay(text, yes, no) {}
    }

    fun capturing(): Boolean = TrackService.live != null

    fun stopScreen() {
        app.stopService(Intent(app, TrackService::class.java))
    }

    fun grab(): Frame? = TrackService.live?.grab()

    /** A picture file's pixels, as Android reads it: HoYoLAB's map art is WebP, which the OpenCV in the app can't read. Null: no picture. */
    fun picture(data: ByteArray): Frame? {
        val bitmap = BitmapFactory.decodeByteArray(data, 0, data.size) ?: return null
        val pixels = ByteBuffer.allocate(bitmap.byteCount)  // red, green, blue, alpha: as grab() gives them
        bitmap.copyPixelsToBuffer(pixels)
        return Frame(pixels.array(), bitmap.rowBytes / 4, bitmap.height, bitmap.width, bitmap.height).also { bitmap.recycle() }
    }

    fun badge(json: String) = ui { Badge.show(app, if (json == "null") null else JSONObject(json)) }

    fun minimap(json: String) = ui { Mini.show(app, if (json == "null") null else JSONObject(json)) }

    fun pip(on: Boolean) {
        floats = on
        ui { activity?.floats() }
    }

    /** Screens an app can be on. Not the one Android makes for the screen capture, which is ours alone. */
    private fun others(): List<Display> = app.service<DisplayManager>().displays.filter {
        it.displayId != Display.DEFAULT_DISPLAY && it.flags and Display.FLAG_PRIVATE == 0 && it.state != Display.STATE_OFF
    }

    fun displays(): Int = 1 + others().size

    /** This device's addresses on networks around it, each with its interface's name: [["wlan0", "192.168.1.20"]]. For the
     *  link a second phone opens the map with. The mobile network's are left out here by kind, in droid.py by name. */
    fun addresses(): String = try {
        JSONArray(NetworkInterface.getNetworkInterfaces().toList().filter { it.isUp && !it.isLoopback && !it.isPointToPoint }.flatMap { net ->
            net.inetAddresses.toList().filter { it is Inet4Address && it.isSiteLocalAddress }.map { JSONArray(listOf(net.name, it.hostAddress)) }
        }).toString()
    } catch (e: Exception) {  // SocketException, or a device that hides them
        Log.w(TAG, "network addresses", e)
        "[]"
    }

    /** Puts Catlas on the screen the game isn't on. False: there is no such screen, or Android won't have it. */
    fun otherScreen(): Boolean {
        val to = others().firstOrNull()?.displayId
        return onUi(false) {
            val a = activity
            when {
                a == null -> false
                a.screen() != Display.DEFAULT_DISPLAY -> true
                to == null -> false
                else -> a.moveTo(to)
            }
        }
    }

    fun saveAs(what: String, name: String, mime: String) = ui { activity?.saveAs(what, name, mime) }

    fun pick(what: String, many: Boolean) = ui { activity?.pick(what, many) }

    fun ask(event: String, text: String, yes: String, no: String) = ui { activity?.ask(event, text, yes, no) }

    fun askText(what: String, title: String, prompt: String) = ui { activity?.askText(what, title, prompt) }

    /** Copies a file the app wrote in its own folder to where the person said, see saveAs. */
    fun deliver(path: String, uri: String): Boolean = try {
        app.contentResolver.openOutputStream(Uri.parse(uri), "wt")!!.use { out -> File(path).inputStream().use { it.copyTo(out) } }
        true
    } catch (e: Exception) {
        Log.w(TAG, "could not save $uri", e)
        false
    }
}
