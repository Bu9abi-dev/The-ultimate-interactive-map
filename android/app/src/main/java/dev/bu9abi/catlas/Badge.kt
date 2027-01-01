package dev.bu9abi.catlas

import android.animation.Keyframe
import android.animation.ObjectAnimator
import android.animation.PropertyValuesHolder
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
import android.text.method.ScrollingMovementMethod
import android.util.DisplayMetrics
import android.util.Log
import android.util.LruCache
import android.util.TypedValue
import android.view.Display
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.view.animation.LinearInterpolator
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * What's next to you, over the game: one thing or two, each with its picture and hint. app.ClaimBadge on the PC. Here it
 * has buttons to claim or skip, as a phone has no hotkeys. droid.Badge says what to show; all of it runs on the main thread.
 *
 * A finger moves it: where it is dropped is its place from then on (droid.on_badge saves it as the Position setting).
 * A tap on its icon folds it to that round icon alone, and a tap on that opens it again.
 *
 * A window over other apps, so only once the person allowed that in Android's settings. It never takes the game's
 * focus, and stays off the game's minimap, which the screen capture reads.
 */
object Badge {
    private const val PHOTO = 140  // dp across at 100 %: it lies over the game, on a screen a hand wide
    private val INK = Color.rgb(226, 232, 240)
    private val GREEN = Color.rgb(34, 197, 94)
    private var context: Context? = null
    private var root: Card? = null
    private var shown: JSONObject? = null  // what it shows
    private var touched = false  // a finger is on it: drawn anew, it would lose that finger
    private var waits = false  // so what came meanwhile waits here
    private var waiting: JSONObject? = null
    private var moved: String? = null  // where a finger dropped it, until droid.py says the same
    private var folded: Boolean? = null  // only its icons show. Remembered, see fold()
    private val leaving = HashMap<String, Long>()  // when each claimed thing began to blink
    private val blinks = ArrayList<ObjectAnimator>()
    private val hints = ArrayList<TextView>()
    private val pictures = LruCache<String, Bitmap>(6)

    fun show(app: Context, what: JSONObject?) {
        if (touched) {
            waits = true
            waiting = what
            return
        }
        shown = what
        if (what == null || !Settings.canDrawOverlays(app)) return hide()
        try {
            val c = context ?: screenContext(app).also { context = it }
            if (folded == null) folded = prefs(c).getBoolean("folded", false)
            moved?.let { if (what.getJSONArray("spot").toString() == it) moved = null else what.put("spot", JSONArray(it)) }
            val wm = c.service<WindowManager>()
            val view = root ?: Card(c)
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
        blinks.forEach { it.cancel() }
        blinks.clear()
        try {
            context?.service<WindowManager>()?.removeView(view)
        } catch (e: RuntimeException) {
            Log.w(TAG, "badge", e)
        }
    }

    /** A context of the device's first screen, where the game is, also while Catlas itself is on the other one. */
    fun screenContext(app: Context): Context {
        val first = app.createDisplayContext(app.service<DisplayManager>().getDisplay(Display.DEFAULT_DISPLAY))
        return if (Build.VERSION.SDK_INT >= 30) first.createWindowContext(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, null) else first
    }

    private fun prefs(c: Context) = c.applicationContext.getSharedPreferences("badge", Context.MODE_PRIVATE)

    /** The finger is off it: what came meanwhile is shown now. */
    private fun caughtUp() {
        touched = false
        if (waits) context?.let { show(it, waiting) }
        waits = false
        waiting = null
    }

    private fun fold() {
        val c = context ?: return
        folded = folded != true
        prefs(c).edit().putBoolean("folded", folded == true).apply()
        Log.d(TAG, "badge folded: $folded")
        show(c, shown)
    }

    /** From the card's corner to the middle of its first icon: that point is what `spot` names. */
    private fun half(what: JSONObject, dp: Float) = ((if (folded == true) 4 else 8) + 22 * what.getInt("badge") / 100f) * dp

    private fun screen(wm: WindowManager) = DisplayMetrics().also { @Suppress("DEPRECATION") wm.defaultDisplay.getRealMetrics(it) }

    private fun fill(view: LinearLayout, what: JSONObject) {
        val c = view.context
        val dp = c.resources.displayMetrics.density
        val size = what.getInt("badge") / 100f
        val photo = what.getInt("photo") / 100f
        val small = folded == true
        val slots = what.getJSONArray("slots")
        blinks.forEach { it.cancel() }
        blinks.clear()
        hints.clear()
        view.removeAllViews()
        leaving.keys.retainAll((0 until slots.length()).map { slots.getJSONObject(it).getString("id") }.toSet())
        for (i in 0 until slots.length()) {
            val slot = slots.getJSONObject(i)
            val id = slot.getString("id")
            val done = slot.getBoolean("done")
            val pad = ((if (small) 4 else 8) * dp).toInt()
            val side = (44 * dp * size).toInt()
            val card = LinearLayout(c).apply {
                orientation = LinearLayout.VERTICAL
                background = box(Color.argb(205, 15, 15, 35), if (small) side.toFloat() else 14 * dp)
                setPadding(pad, pad, pad, pad)
            }
            val row = LinearLayout(c).apply { gravity = Gravity.CENTER_VERTICAL }
            row.addView(icon(c, slot, side, done, dp).apply { setOnClickListener { fold() } }, side, side)
            if (small) card.setOnClickListener { fold() }
            else if (done) row.addView(text(c, "✓", 18f * size, true), LinearLayout.LayoutParams(-2, -2).apply { marginStart = (10 * dp).toInt() })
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
            // as wide as it needs. Left to the card, the row was as narrow as the floor's name or the photo under it, and the buttons were cut off
            card.addView(row, LinearLayout.LayoutParams(-2, -2))
            val wide = (PHOTO * dp * photo).toInt()
            if (!small) slot.getString("floor").takeIf { it.isNotEmpty() }?.let {
                card.addView(text(c, it, 13f * size, true), LinearLayout.LayoutParams(-2, -2).apply { topMargin = (4 * dp).toInt() })
            }
            if (!small) picture(slot.getString("img"))?.let {
                val image = ImageView(c).apply {
                    setImageBitmap(it)
                    scaleType = ImageView.ScaleType.CENTER_CROP
                    background = box(Color.BLACK, 10 * dp)
                    clipToOutline = true  // round corners, as the background has them
                }
                card.addView(image, LinearLayout.LayoutParams(wide, wide * 9 / 16).apply { topMargin = (6 * dp).toInt() })
            }
            if (!small) slot.getString("hint").takeIf { it.isNotEmpty() }?.let {
                val hint = text(c, it, 13f * max(1f, photo), false).apply {
                    maxLines = 3
                    maxWidth = max(wide, (176 * dp).toInt())
                    movementMethod = ScrollingMovementMethod()  // more than three lines: a finger scrolls it, and its edge fades where more is
                    isVerticalFadingEdgeEnabled = true
                    setFadingEdgeLength((14 * dp).toInt())
                }
                hints.add(hint)
                card.addView(hint, LinearLayout.LayoutParams(-2, -2).apply { topMargin = (6 * dp).toInt() })
            }
            if (done) {  // each new picture or hint builds the card anew: the blinking goes on from where it was
                val frames = what.getJSONArray("blink")  // app.BadgeSlot.BLINK: [time 0..1, opacity], and how long all of it takes
                val keys = Array(frames.length()) { k -> frames.getJSONArray(k).let { Keyframe.ofFloat(it.getDouble(0).toFloat(), it.getDouble(1).toFloat()) } }
                val since = leaving.getOrPut(id) { SystemClock.uptimeMillis() }
                blinks.add(ObjectAnimator.ofPropertyValuesHolder(card, PropertyValuesHolder.ofKeyframe(View.ALPHA, *keys)).apply {
                    duration = what.getLong("blinkMs")
                    interpolator = LinearInterpolator()
                    start()
                    currentPlayTime = min(duration, SystemClock.uptimeMillis() - since)
                })
            } else leaving.remove(id)
            view.addView(card, LinearLayout.LayoutParams(-2, -2).apply { if (i > 0) marginStart = ((if (small) 6 else 10) * dp).toInt() })
        }
    }

    /** Where the PC puts it (app.ClaimBadge): `spot` is on a 1920 x 1080 screen, from the side it names. */
    private fun place(view: LinearLayout, wm: WindowManager, what: JSONObject): WindowManager.LayoutParams {
        val m = screen(wm)
        val unspecified = View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED)
        view.measure(unspecified, unspecified)
        val (w, h) = view.measuredWidth to view.measuredHeight
        val s = min(m.widthPixels, m.heightPixels) / 1080f
        val spot = what.getJSONArray("spot")
        val (x, y) = spot.getInt(1) * s to spot.getInt(2) * s
        val half = half(what, m.density)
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

    /** The other way round: where a finger left the badge, as `spot` names places. From the third of the screen it is in. */
    private fun dropped(view: View, at: WindowManager.LayoutParams, wm: WindowManager) {
        val what = shown ?: return
        val m = screen(wm)
        val s = min(m.widthPixels, m.heightPixels) / 1080f
        val half = half(what, m.density)
        val (w, mid) = view.width to at.x + view.width / 2f
        val (side, x) = when {
            mid < m.widthPixels / 3f -> "left" to (at.x + half) / s
            mid > m.widthPixels * 2 / 3f -> "right" to 1920 - (m.widthPixels - at.x - w + half) / s
            else -> "center" to 960 + (mid - m.widthPixels / 2f) / s
        }
        val spot = JSONArray().put(side).put(max(0, x.roundToInt())).put(max(0, ((at.y + half) / s).roundToInt()))
        moved = spot.toString()
        Log.d(TAG, "badge dropped at $moved")
        Host.event("badge", JSONArray().put("spot").put("$side ${spot.getInt(1)} ${spot.getInt(2)}").toString())
        show(view.context, what)  // to where that is: off the game's minimap, if it was dropped there
    }

    /** The badge's window. It follows a finger that drags it, whatever part the finger is on, except text that scrolls. */
    private class Card(c: Context) : LinearLayout(c) {
        private val slop = ViewConfiguration.get(c).scaledTouchSlop
        private var fromX = 0f
        private var fromY = 0f
        private var atX = 0
        private var atY = 0
        private var free = true  // not on a hint that scrolls under the finger
        private var drag = false

        init {
            layoutDirection = View.LAYOUT_DIRECTION_LTR
        }

        override fun dispatchTouchEvent(e: MotionEvent): Boolean {
            val at = layoutParams as? WindowManager.LayoutParams ?: return super.dispatchTouchEvent(e)
            val wm = context.service<WindowManager>()
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    touched = true
                    drag = false
                    fromX = e.rawX
                    fromY = e.rawY
                    atX = at.x
                    atY = at.y
                    free = hints.none { it.isShown && (it.canScrollVertically(1) || it.canScrollVertically(-1)) && on(it, e) }
                }
                MotionEvent.ACTION_MOVE -> {
                    if (free && !drag && hypot(e.rawX - fromX, e.rawY - fromY) > slop) drag = true
                    if (drag) try {
                        val m = screen(wm)
                        at.x = (atX + e.rawX - fromX).roundToInt().coerceIn(0, max(0, m.widthPixels - width))
                        at.y = (atY + e.rawY - fromY).roundToInt().coerceIn(0, max(0, m.heightPixels - height))
                        wm.updateViewLayout(this, at)
                    } catch (x: RuntimeException) {  // the window went while the finger was on it
                        Log.w(TAG, "badge", x)
                    }
                }
            }
            val used = super.dispatchTouchEvent(e)
            if (e.actionMasked == MotionEvent.ACTION_UP || e.actionMasked == MotionEvent.ACTION_CANCEL) {
                touched = false
                if (drag) dropped(this, at, wm)
                drag = false
                caughtUp()
            }
            return used
        }

        override fun onInterceptTouchEvent(e: MotionEvent) = drag  // from here on it is a drag: no button is pressed by it

        override fun onTouchEvent(e: MotionEvent) = true  // on its photo or its edge: the finger stays ours, for a drag

        override fun onDetachedFromWindow() {
            super.onDetachedFromWindow()
            touched = false  // gone with a finger on it: the next badge must not wait for that finger
        }

        private fun on(v: View, e: MotionEvent): Boolean {
            val at = IntArray(2).also { v.getLocationOnScreen(it) }
            return e.rawX >= at[0] && e.rawX < at[0] + v.width && e.rawY >= at[1] && e.rawY < at[1] + v.height
        }
    }

    private fun box(colour: Int, radius: Float) = GradientDrawable().apply { setColor(colour); cornerRadius = radius }

    private fun text(c: Context, text: String, sp: Float, bold: Boolean) = TextView(c).apply {
        this.text = text
        setTextColor(INK)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }

    /** The thing's round icon, or the first letter of what it is when the map has no icon for it. Green once it is claimed. */
    private fun icon(c: Context, slot: JSONObject, side: Int, done: Boolean, dp: Float): View {
        val round = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(if (done) Color.argb(150, 34, 197, 94) else Color.argb(190, 15, 15, 35))
            setStroke((3 * dp).toInt(), if (done) GREEN else Color.rgb(245, 158, 11))
        }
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
