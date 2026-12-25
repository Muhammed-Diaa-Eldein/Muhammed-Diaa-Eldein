package com.mantistours.field

import android.os.Looper
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.lifecycle.ViewModelProvider
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.work.testing.WorkManagerTestInitHelper
import com.github.takahirom.roborazzi.captureRoboImage
import com.mantistours.field.state.AppViewModel
import com.mantistours.field.state.Screen
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.util.concurrent.TimeUnit

/**
 * Starts the real app on this computer (no phone, no camera) and walks through a whole job with
 * the practice camera: skip sign-in, make a job, take three photos, look at the files and the
 * send tab, open Settings. A picture of every screen is saved in app/build/screens/<language>/.
 *
 * It shows that the app starts, that each screen draws, and that the taps lead where they should.
 * It does not show how the app behaves on a real phone, with a real camera or a real office.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w412dp-h892dp-xxhdpi")
abstract class ScreensTest(private val lang: String) {
    @get:Rule
    val rule = createEmptyComposeRule()

    private val app: MantisApp get() = ApplicationProvider.getApplicationContext()
    private lateinit var scenario: ActivityScenario<MainActivity>
    private lateinit var language: String

    @Test
    fun aWholeJob() = walkThrough(lang)

    private fun walkThrough(lang: String) {
        language = lang
        WorkManagerTestInitHelper.initializeTestWorkManager(app)
        app.settings.language = lang
        app.settings.countdownSeconds = 1
        scenario = ActivityScenario.launch(MainActivity::class.java)

        // 1. first start: the sign-in screen, which can be skipped
        waitFor(R.string.signin_title)
        picture("01-sign-in")
        tap(R.string.signin_skip)

        // 2. no jobs yet
        waitFor(R.string.jobs_empty_title)
        picture("02-jobs-empty")
        tap(R.string.jobs_new)

        // 3. a new job
        waitFor(R.string.newjob_note)
        val fields = rule.onAllNodes(hasSetTextAction())
        fields[0].performTextInput(if (lang == "ar") "بيوت النيل" else "Nile Homes")
        fields[1].performTextInput(if (lang == "ar") "برج ب، شقة 12" else "Tower B, flat 12")
        settle()
        picture("03-new-job")
        tap(R.string.newjob_create)

        // 4. the job, camera not connected
        waitFor(R.string.cam_practice)
        picture("04-photos-no-camera")
        tap(R.string.cam_practice)

        // 5. the practice camera
        waitFor(R.string.cam_practice_on)
        tap(R.string.scan_button)
        settle()
        picture("05-practice-camera")

        // 6. three photos, one per stop
        for (n in 1..3) {
            tap(R.string.shoot_button)
            waitForText(text(R.string.stop_n, n), seconds = 60)
        }
        picture("06-three-photos")
        val dir = (viewModel().screens.value.last() as Screen.Job).dir
        val kept = File(dir, "capture.json").readText()
        assertEquals("three photos are in the capture record", 3, Regex("\"status\"\\s*:\\s*\"KEPT\"").findAll(kept).count())

        // 7. the other two tabs
        tap(R.string.tab_files)
        settle()
        picture("07-files")
        tap(R.string.tab_send)
        settle()
        picture("08-send")

        // 8. back to the list, which now has the job
        scenario.onActivity { viewModel(it).back() }
        waitFor(R.string.jobs_new)
        settle()
        picture("09-jobs")

        // 9. settings and the clock card
        scenario.onActivity { viewModel(it).open(Screen.Settings) }
        waitFor(R.string.settings_language)
        picture("10-settings")
        // The clock card redraws on every frame and so never comes to rest: step the frames by hand.
        rule.mainClock.autoAdvance = false
        scenario.onActivity { viewModel(it).open(Screen.ClockCard) }
        repeat(5) {
            shadowOf(Looper.getMainLooper()).idleFor(50, TimeUnit.MILLISECONDS)
            rule.mainClock.advanceTimeByFrame()
        }
        picture("11-clock-card")
        rule.mainClock.autoAdvance = true
        scenario.close()
    }

    // ------------------------------------------------------------------ helpers

    private fun viewModel(activity: MainActivity) = ViewModelProvider(activity)[AppViewModel::class.java]

    private fun viewModel(): AppViewModel {
        lateinit var vm: AppViewModel
        scenario.onActivity { vm = viewModel(it) }
        return vm
    }

    private fun text(id: Int, vararg args: Any): String {
        lateinit var s: String
        scenario.onActivity { s = it.getString(id, *args) }
        return s
    }

    private fun tap(id: Int) {
        rule.onAllNodesWithText(text(id)).onFirst().performClick()
        settle()
    }

    private fun waitFor(id: Int, seconds: Int = 30) = waitForText(text(id), seconds)

    /** Lets the app's own clocks and background work run until the text is on the screen. */
    private fun waitForText(wanted: String, seconds: Int = 30) {
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds.toLong())
        while (true) {
            settle()
            val found = rule.onAllNodesWithText(wanted, substring = true).fetchSemanticsNodes().isNotEmpty()
            if (found) return
            assertTrue("\"$wanted\" did not appear within $seconds s ($language)", System.nanoTime() < end)
            Thread.sleep(25)
        }
    }

    private fun settle() {
        repeat(3) {
            shadowOf(Looper.getMainLooper()).idleFor(120, TimeUnit.MILLISECONDS)
            rule.waitForIdle()
        }
    }

    private fun picture(name: String) {
        val dir = File(System.getProperty("mantis.screens.dir") ?: "build/screens", language)
        dir.mkdirs()
        rule.onRoot().captureRoboImage(File(dir, "$name.png").path)
    }
}

// One class per language: each then runs in a fresh process, as a freshly installed app would.
class ScreensEnglishTest : ScreensTest("en")

class ScreensArabicTest : ScreensTest("ar")
