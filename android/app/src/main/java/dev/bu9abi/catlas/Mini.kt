package dev.bu9abi.catlas

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.Typeface
import android.provider.Settings
import android.util.DisplayMetrics
import android.util.Log
import android.util.LruCache
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.min

/**
 * Pins and the route's line on the game's own minimap: app.MinimapOverlay on the PC. droid.MiniMap says what to draw,
 * in px of a screen 1080 px high, and takes it away when the tracker misses, since the screen capture sees it too.
 *
 * A window over other apps, like the badge, so only once the person allowed that. No finger touches it: a tap on the
 * game's minimap still opens the game's map.
 */
object Mini {
    private val DARK = Color.argb(170, 7, 8, 12)
    private val GOLD = Color.rgb(242, 196, 109)
    private val ROUTE = Color.rgb(45, 212, 191)
    private var context: Context? = null
    private var view: Drawing? = null
    private var at = ""  // where the window is: Android is asked to move it only when that changes
    private val pictures = LruCache<String, Bitmap>(24)

    fun show(app: Context, what: JSONObject?) {
        if (what == null || !Settings.canDrawOverlays(app)) return hide()
        try {
            val c = context ?: Badge.screenContext(app).also { context = it }
            val wm = c.service<WindowManager>()
            val m = DisplayMetrics()
            @Suppress("DEPRECATION") wm.defaultDisplay.getRealMetrics(m)
            val s = min(m.widthPixels, m.heightPixels) / 1080f
            val box = what.getJSONArray("at")
            val side = (box.getDouble(2) * s).toInt()
            val where = WindowManager.LayoutParams(side, side, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                    or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT).apply {
                gravity = Gravity.TOP or Gravity.LEFT  // from the screen's real corner, as the capture counts
                if (android.os.Build.VERSION.SDK_INT >= 28) layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
                x = (box.getDouble(0) * s).toInt()
                y = (box.getDouble(1) * s).toInt()
                alpha = 0.8f  // Android 12 and newer pass a touch on through another app's window only when it is this see-through
                title = "Catlas minimap"
            }
            val v = view ?: Drawing(c)
            v.what = what
            v.s = s
            val key = "${where.x},${where.y},$side"
            if (view == null) wm.addView(v, where) else if (key != at) wm.updateViewLayout(v, where)
            if (key != at) Log.d(TAG, "minimap at $key")
            at = key
            view = v
            v.invalidate()
        } catch (e: RuntimeException) {  // Android took the permission back, or the screen went away
            Log.w(TAG, "minimap", e)
            hide()
        }
    }

    private fun hide() {
        val v = view ?: return
        view = null
        at = ""
        try {
            context?.service<WindowManager>()?.removeView(v)
        } catch (e: RuntimeException) {
            Log.w(TAG, "minimap", e)
        }
    }

    private fun picture(path: String): Bitmap? {
        if (path.isEmpty()) return null
        return pictures.get(path) ?: BitmapFactory.decodeFile(path)?.also { pictures.put(path, it) }
    }

    /** app.MinimapOverlay.paintEvent, with what it works out already done in droid.MiniMap. */
    private class Drawing(c: Context) : View(c) {
        var what = JSONObject()
        var s = 1f
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)

        private fun fill(colour: Int) = paint.apply { style = Paint.Style.FILL; color = colour }
        private fun stroke(colour: Int, width: Float) = paint.apply {
            style = Paint.Style.STROKE; color = colour; strokeWidth = width; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND
        }
        private fun JSONArray.px(i: Int) = getDouble(i).toFloat() * s
        private fun triangle(ax: Float, ay: Float, bx: Float, by: Float, cx: Float, cy: Float) =
            Path().apply { moveTo(ax, ay); lineTo(bx, by); lineTo(cx, cy); close() }

        override fun onDraw(canvas: Canvas) {
            val f = what.optDouble("f", 1.0).toFloat() * s  // the PC's pen widths, on this minimap's size
            val mid = width / 2f
            canvas.save()
            canvas.clipPath(Path().apply { addCircle(mid, mid, what.optDouble("r", 0.0).toFloat() * s, Path.Direction.CW) })
            val line = what.getJSONArray("line")
            if (line.length() > 1) {
                val path = Path()
                for (i in 0 until line.length()) line.getJSONArray(i).let { if (i == 0) path.moveTo(it.px(0), it.px(1)) else path.lineTo(it.px(0), it.px(1)) }
                canvas.drawPath(path, stroke(DARK, 5.5f * f))  // dark edge: shows on snow and sea alike
                canvas.drawPath(path, stroke(ROUTE, 3f * f))
            }
            val stops = what.getJSONArray("stops")
            for (i in 0 until stops.length()) stops.getJSONArray(i).let {
                canvas.drawCircle(it.px(0), it.px(1), 4f * f, fill(ROUTE))
                canvas.drawCircle(it.px(0), it.px(1), 4f * f, stroke(DARK, 1.5f * f))
            }
            val pins = what.getJSONArray("pins")
            for (i in 0 until pins.length()) pins.getJSONArray(i).let {
                val (x, y, ring) = Triple(it.px(0), it.px(1), it.px(3))
                canvas.drawCircle(x, y, ring, fill(Color.argb(150, 7, 8, 12)))
                canvas.drawCircle(x, y, ring, stroke(Color.parseColor(it.getString(5)), it.getDouble(4).toFloat() * s))
                picture(it.getString(6))?.let { p ->
                    val k = it.px(2) / maxOf(p.width, p.height)
                    paint.style = Paint.Style.FILL; paint.color = Color.WHITE
                    canvas.drawBitmap(p, null, RectF(x - p.width * k / 2, y - p.height * k / 2, x + p.width * k / 2, y + p.height * k / 2), paint)
                }
                if (it.getBoolean(7)) {  // underground: a small gold ▼ at the lower right, "go down to reach it"
                    val (tx, ty, k) = Triple(x + ring * 0.75f, y + ring * 0.75f, maxOf(4f * f, it.px(2) * 0.28f))
                    val down = triangle(tx - k, ty - k * 0.6f, tx + k, ty - k * 0.6f, tx, ty + k * 0.8f)
                    canvas.drawPath(down, fill(GOLD))
                    canvas.drawPath(down, stroke(Color.argb(230, 7, 8, 12), 1.5f * f))
                }
            }
            canvas.restore()
            val arrows = what.getJSONArray("arrows")  // on the rim, toward what is just off the minimap
            for (i in 0 until arrows.length()) arrows.getJSONArray(i).let {
                val (x, y) = it.px(0) to it.px(1)
                val (ux, uy) = it.getDouble(2).toFloat() to it.getDouble(3).toFloat()
                val (bx, by) = x - ux * 11 * f to y - uy * 11 * f
                val tip = triangle(x, y, bx - uy * 6 * f, by + ux * 6 * f, bx + uy * 6 * f, by - ux * 6 * f)
                canvas.drawPath(tip, fill(Color.parseColor(it.getString(4))))
                canvas.drawPath(tip, stroke(Color.argb(200, 7, 8, 12), 1.5f * f))
            }
            val hop = what.optString("hop")  // the route says to teleport now
            if (hop.isNotEmpty()) {
                paint.textSize = 12f * f
                paint.typeface = Typeface.DEFAULT_BOLD
                paint.textAlign = Paint.Align.CENTER
                val w = paint.measureText(hop) + 18 * f
                val pill = RectF(mid - w / 2, height - 21f * f, mid + w / 2, height - 1f * f)
                canvas.drawRoundRect(pill, 10 * f, 10 * f, fill(Color.argb(225, 7, 8, 12)))
                canvas.drawRoundRect(pill, 10 * f, 10 * f, stroke(ROUTE, 1.5f * f))
                canvas.drawText(hop, mid, pill.centerY() - (paint.descent() + paint.ascent()) / 2, fill(Color.rgb(238, 241, 247)))
            }
        }
    }
}
