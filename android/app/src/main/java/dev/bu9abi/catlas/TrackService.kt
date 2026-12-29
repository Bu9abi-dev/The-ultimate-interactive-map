package dev.bu9abi.catlas

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.SystemClock
import android.util.DisplayMetrics
import android.util.Log
import android.view.Display
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Reads the game's screen with Android's screen capture, after the person said yes to Android's own question
 * (MainActivity.askScreen). Android shows the whole first screen; only its top left corner, where the game has its
 * minimap, is ever copied out of the picture, and only when the Python side asks for one (grab).
 *
 * A foreground service, as Android wants for this: its notification is up for as long as the screen is read.
 */
class TrackService : Service() {
    private val thread = HandlerThread("catlas-capture").apply { start() }
    private val handler = Handler(thread.looper)
    private val lock = Any()
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var reader: ImageReader? = null
    private var newest: Image? = null  // the last picture Android made, not copied yet
    private var quiet = false  // the app itself is ending the capture: nothing to tell it

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) {
            gone()
            return START_NOT_STICKY
        }
        // first of all: Android gives a service started this way a few seconds to show its notification
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        else startForeground(1, notification())
        val ok = projection != null || try {
            @Suppress("DEPRECATION") begin(intent!!.getIntExtra(CODE, 0), intent.getParcelableExtra(DATA)!!)
            true
        } catch (e: Exception) {
            Log.e(TAG, "screen capture did not start", e)
            false
        }
        if (ok) live = this else stopSelf()
        Host.event("screen", "[$ok]")
        return START_NOT_STICKY
    }

    private fun begin(code: Int, data: Intent) {
        val p = service<MediaProjectionManager>().getMediaProjection(code, data)
        projection = p
        p.registerCallback(object : MediaProjection.Callback() {
            override fun onStop() = gone()  // from Android's own notification, or another app took the screen
        }, handler)
        // The game is played with the screen on its side, whichever way the device is held right now
        val m = DisplayMetrics()
        @Suppress("DEPRECATION") service<DisplayManager>().getDisplay(Display.DEFAULT_DISPLAY).getRealMetrics(m)
        val (long, short) = max(m.widthPixels, m.heightPixels) to min(m.widthPixels, m.heightPixels)
        val scale = min(1f, (if (BuildConfig.FLAVOR == "lite") 720f else 1080f) / short)  // smaller pictures cost the game less
        val (w, h) = (long * scale).roundToInt() to (short * scale).roundToInt()
        val r = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 4)
        reader = r
        r.setOnImageAvailableListener({
            val image = try {
                it.acquireLatestImage()
            } catch (e: IllegalStateException) {
                null
            }
            if (image != null) synchronized(lock) {
                newest?.close()
                newest = image
            }
        }, handler)
        display = p.createVirtualDisplay(NAME, w, h, m.densityDpi, DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, r.surface, null, handler)
        Log.i(TAG, "screen capture: ${w}x$h of ${m.widthPixels}x${m.heightPixels}")
    }

    /** The newest picture's top left corner (tracker.CORNER_1080P: 648 x 360 of 1080 px in height), or null when there is no new one. */
    fun grab(): Frame? {
        synchronized(lock) {  // held to the end: onDestroy() must not take the picture away under the copy
            val image = newest ?: return null
            newest = null
            try {
                val plane = image.planes[0]
                val buffer = plane.buffer
                val w = min(image.width, image.height * 648 / 1080)
                val h = image.height / 3
                val out = ByteArray(w * h * 4)
                for (y in 0 until h) {
                    buffer.position(y * plane.rowStride)
                    buffer.get(out, y * w * 4, w * 4)
                }
                return Frame(out, w, h, image.width, image.height)
            } finally {
                image.close()
            }
        }
    }

    /** The capture is over and the app doesn't know yet: droid.on_screen_gone() stops tracking. */
    private fun gone() {
        if (!quiet) Host.event("screen_gone", "[]")
        stopSelf()
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        // Catlas was swiped away: reading the screen ends with it. Not when only its floating window was closed, which
        // Android treats the same way: the game is still followed then, for the badge.
        if (SystemClock.elapsedRealtime() - Host.floatClosed > 3000) gone()
    }

    override fun onDestroy() {
        quiet = true
        if (live === this) live = null
        display?.release()
        projection?.stop()
        synchronized(lock) {
            newest?.close()
            newest = null
            reader?.close()
        }
        thread.quitSafely()
        super.onDestroy()
    }

    private fun notification(): Notification {
        service<NotificationManager>().createNotificationChannel(
            NotificationChannel(NAME, getString(R.string.app_name), NotificationManager.IMPORTANCE_LOW))
        val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), flags)
        val stop = PendingIntent.getService(this, 0, Intent(this, TrackService::class.java).setAction(STOP), flags)
        return Notification.Builder(this, NAME)
            .setSmallIcon(R.drawable.ic_stat)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(Host.note)
            .setStyle(Notification.BigTextStyle().bigText(Host.note))
            .setContentIntent(open)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(null, Host.stop, stop).build())
            .build()
    }

    companion object {
        private const val NAME = "catlas"
        private const val STOP = "stop"
        private const val CODE = "code"
        private const val DATA = "data"
        @Volatile var live: TrackService? = null  // the one that is reading the screen now

        fun start(context: Context, code: Int, data: Intent) {
            context.startForegroundService(Intent(context, TrackService::class.java).putExtra(CODE, code).putExtra(DATA, data))
        }
    }
}
