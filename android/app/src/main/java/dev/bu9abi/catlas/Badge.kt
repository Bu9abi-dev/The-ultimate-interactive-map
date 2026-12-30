package dev.bu9abi.catlas

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.hardware.display.DisplayManager
import android.os.Build
import android.os.SystemClock
import android.provider.Settings
import android.text.TextUtils
import android.util.DisplayMetrics
import android.util.Log
import android.util.LruCache
import android.util.TypedValue
import android.view.Display
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.max
import kotlin.math.min

/**
 * What's next to you, over the game: one thing or two, each with its picture and hint. app.ClaimBadge on the PC. Here it
 * has buttons to claim or skip, as a phone has no hotkeys. droid.Badge says what to show; all of it runs on the main thread.
 *
 * A window over other apps, so only once the person allowed that in Android's settings. It never takes the game's
 * focus, and stays off the game's minimap, which the screen capture reads.
 */
object Badge {
    private const val FADE = 1800L  // app.BadgeSlot.BLINK_MS: a claimed thing turns green, then goes
    private val INK = Color.rgb(226, 232, 240)
    private var context: Context? = null
    private var root: LinearLayout? = null
    private val leaving = HashMap<String, Long>()  // when each claimed thing began to fade
    private val pictures = LruCache<String, Bitmap>(6)

    fun show(app: Context, what: JSONObject?) {
        if (what == null || !Settings.canDrawOverlays(app)) return hide()
        try {
            val c = context ?: screenContext(app).also { context = it }
            val wm = c.service<WindowManager>()
            val view = root ?: LinearLayout(c).apply { layoutDirection = View.LAYOUT_DIRECTION_LTR }
            fill(view, what)
            val at = place(view, wm, what)
            if (root == null) wm.addView(view, at) else wm.updateViewLayout(view, at)
            root = view
        } catch (e: RuntimeException) {  // Android took the permission back, or the screen went away
            Log.w(TAG, "badge", e)
            hide()
        }
    }

    private fun hide() {
        val view = root ?: return
        root = null
        leaving.clear()
        try {
            context?.service<WindowManager>()?.removeView(view)
        } catch (e: RuntimeException) {
            Log.w(TAG, "badge", e)
        }
    }

    /** A context of the device's first screen, where the game is, also while Catlas itself is on the other one. */
    private fun screenContext(app: Context): Context {
        val first = app.createDisplayContext(app.service<DisplayManager>().getDisplay(Display.DEFAULT_DISPLAY))
        return if (Build.VERSION.SDK_INT >= 30) first.createWindowContext(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, null) else first
    }

    private fun fill(view: LinearLayout, what: JSONObject) {
        val c = view.context
        val dp = c.resources.displayMetrics.density
        val size = what.getInt("badge") / 100f
        val photo = what.getInt("photo") / 100f
        val slots = what.getJSONArray("slots")
        view.removeAllViews()
        leaving.keys.retainAll((0 until slots.length()).map { slots.getJSONObject(it).getString("id") }.toSet())
        for (i in 0 until slots.length()) {
            val slot = slots.getJSONObject(i)
            val id = slot.getString("id")
            val done = slot.getBoolean("done")
            val card = LinearLayout(c).apply {
                orientation = LinearLayout.VERTICAL
                background = box(Color.argb(205, 15, 15, 35), 14 * dp)
                setPadding((8 * dp).toInt(), (8 * dp).toInt(), (8 * dp).toInt(), (8 * dp).toInt())
            }
            val row = LinearLayout(c).apply { gravity = Gravity.CENTER_VERTICAL }
            val side = (44 * dp * size).toInt()
            row.addView(icon(c, slot, side, if (done) Color.rgb(34, 197, 94) else Color.rgb(245, 158, 11), dp), side, side)
            if (done) row.addView(text(c, "✓", 18f * size, true), LinearLayout.LayoutParams(-2, -2).apply { marginStart = (10 * dp).toInt() })
            else for ((action, label, colour) in listOf(Triple("claim", what.getString("claim"), Color.rgb(15, 118, 110)),
                                                         Triple("skip", what.getString("skip"), Color.argb(46, 255, 255, 255)))) {
                val button = text(c, label, 14f * max(1f, size), true).apply {
                    gravity = Gravity.CENTER
                    minHeight = max((44 * dp * size).toInt(), (44 * dp).toInt())  // a finger needs this much, however small the badge
                    minWidth = (64 * dp).toInt()
                    setPadding((14 * dp).toInt(), 0, (14 * dp).toInt(), 0)
                    background = RippleDrawable(ColorStateList.valueOf(Color.argb(70, 255, 255, 255)), box(colour, 12 * dp), null)
                    setOnClickListener { Host.event("badge", JSONArray().put(action).put(id).toString()) }
                }
                row.addView(button, LinearLayout.LayoutParams(-2, -2).apply { marginStart = (8 * dp).toInt() })
            }
            card.addView(row)
            val wide = (200 * dp * photo).toInt()
            slot.getString("floor").takeIf { it.isNotEmpty() }?.let {
                card.addView(text(c, it, 13f * size, true), LinearLayout.LayoutParams(-2, -2).apply { topMargin = (4 * dp).toInt() })
            }
            picture(slot.getString("img"))?.let {
                val image = ImageView(c).apply {
                    setImageBitmap(it)
                    scaleType = ImageView.ScaleType.CENTER_CROP
                    background = box(Color.BLACK, 10 * dp)
                    clipToOutline = true  // round corners, as the background has them
                }
                card.addView(image, LinearLayout.LayoutParams(wide, wide * 9 / 16).apply { topMargin = (6 * dp).toInt() })
            }
            slot.getString("hint").takeIf { it.isNotEmpty() }?.let {
                val hint = text(c, it, 13f * photo, false).apply { maxLines = 4; ellipsize = TextUtils.TruncateAt.END; maxWidth = max(wide, (160 * dp).toInt()) }
                card.addView(hint, LinearLayout.LayoutParams(-2, -2).apply { topMargin = (6 * dp).toInt() })
            }
            if (done) {  // each new picture or hint builds the card anew: the fade goes on from where it was
                val since = leaving.getOrPut(id) { SystemClock.uptimeMillis() }
                val left = max(0L, FADE - (SystemClock.uptimeMillis() - since))
                card.alpha = left / FADE.toFloat()
                card.animate().alpha(0f).setDuration(left).start()
            } else leaving.remove(id)
            view.addView(card, LinearLayout.LayoutParams(-2, -2).apply { if (i > 0) marginStart = (10 * dp).toInt() })
        }
    }

    /** Where the PC puts it (app.ClaimBadge._pos): `spot` is on a 1920 x 1080 screen, from the side it names. */
    private fun place(view: LinearLayout, wm: WindowManager, what: JSONObject): WindowManager.LayoutParams {
        val m = DisplayMetrics()
        @Suppress("DEPRECATION") wm.defaultDisplay.getRealMetrics(m)
        val unspecified = View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED)
        view.measure(unspecified, unspecified)
        val (w, h) = view.measuredWidth to view.measuredHeight
        val s = min(m.widthPixels, m.heightPixels) / 1080f
        val spot = what.getJSONArray("spot")
        val (x, y) = spot.getInt(1) * s to spot.getInt(2) * s
        val half = (8 + 22 * what.getInt("badge") / 100f) * m.density  // from the card's corner to the middle of the icon
        var left = when (spot.getString(0)) {
            "left" -> x - half
            "center" -> m.widthPixels / 2f + x - 960 * s - w / 2f
            else -> m.widthPixels - (1920 * s - x) + half - w
        }.coerceIn(0f, max(0, m.widthPixels - w).toFloat())
        var top = (y - half).coerceIn(0f, max(0, m.heightPixels - h).toFloat())
        val map = what.getJSONArray("minimap")  // off the game's minimap, which tracking reads
        val gap = 8 * m.density
        if (y < (map.getInt(1) + map.getInt(3)) * s) left = max(left, (map.getInt(0) + map.getInt(2)) * s + gap)
        else top = max(top, (map.getInt(1) + map.getInt(3)) * s + gap)
        Log.d(TAG, "badge at ${left.toInt()},${top.toInt()} ${w}x$h")
        return WindowManager.LayoutParams(-2, -2, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.LEFT  // from the screen's real corner, also where the camera is cut out
            if (Build.VERSION.SDK_INT >= 28) layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
            this.x = left.toInt()
            this.y = top.toInt()
            title = "Catlas badge"
        }
    }

    private fun box(colour: Int, radius: Float) = GradientDrawable().apply { setColor(colour); cornerRadius = radius }

    private fun text(c: Context, text: String, sp: Float, bold: Boolean) = TextView(c).apply {
        this.text = text
        setTextColor(INK)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }

    /** The thing's round icon, or the first letter of what it is when the map has no icon for it. */
    private fun icon(c: Context, slot: JSONObject, side: Int, ring: Int, dp: Float): View {
        val round = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.argb(190, 15, 15, 35)); setStroke((3 * dp).toInt(), ring) }
        val picture = picture(slot.getString("icon"))
            ?: return text(c, slot.getString("letter"), 16f, true).apply { gravity = Gravity.CENTER; background = round }
        return ImageView(c).apply {
            setImageBitmap(picture)
            background = round
            val pad = side / 6
            setPadding(pad, pad, pad, pad)
        }
    }

    private fun picture(path: String): Bitmap? {
        if (path.isEmpty()) return null
        return pictures.get(path) ?: BitmapFactory.decodeFile(path)?.also { pictures.put(path, it) }
    }
}
