package dev.bu9abi.catlas

import android.app.Activity
import android.graphics.BitmapFactory
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.WindowManager
import android.widget.ImageView
import java.io.File

/**
 * Stands in for the game on an emulator: shows the pictures in files/game one after the other, over the whole screen and
 * on its side, as Genshin is. tests/android_e2e.py draws them from a made-up map. Not in the APKs people get.
 */
class FakeGameActivity : Activity() {
    private val handler = Handler(Looper.getMainLooper())

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT >= 28) window.attributes = window.attributes.apply {
            layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        }
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
        val view = ImageView(this).apply { scaleType = ImageView.ScaleType.FIT_XY }
        setContentView(view)
        val pictures = File(filesDir, "game").listFiles()?.sorted().orEmpty()
        var i = 0
        handler.post(object : Runnable {
            override fun run() {
                if (pictures.isNotEmpty()) view.setImageBitmap(BitmapFactory.decodeFile(pictures[i++ % pictures.size].path))
                handler.postDelayed(this, 500)
            }
        })
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }
}
