package net.arvos.browserbridge.companion

import org.junit.Assert.*
import org.junit.Test

class PolicyTest {
    @Test fun approvedContextRequiresOriginalAllowedFocusAndLiveConsent() {
        val allowed = setOf("org.mozilla.fenix")
        fun ready(enabled: Boolean = true, same: Boolean = true, focus: String = "org.mozilla.fenix", now: Long = 1000, packages: Set<String> = allowed) =
            Policy.approvedContext(enabled, same, packages, "org.mozilla.fenix", focus, "own.app", 30000, now)
        assertTrue(ready())
        assertFalse(ready(enabled = false))
        assertFalse(ready(same = false))
        assertFalse(ready(focus = "own.app"))
        assertFalse(ready(focus = "com.android.systemui"))
        assertFalse(ready(focus = "other.allowed", packages = allowed + "other.allowed"))
        assertFalse(ready(packages = emptySet()))
        assertFalse(ready(now = 30000))
        assertFalse(ready(now = 30001))
    }
    @Test fun returnFocusNeverExtendsOriginalApprovalExpiry() {
        assertEquals(15000L, Policy.focusDeadline(30000, 10000))
        assertEquals(30000L, Policy.focusDeadline(30000, 29000))
        assertEquals(30000L, Policy.focusDeadline(30000, 31000))
    }
    @Test fun accessibleLabelSkipsEmptyDescriptions() {
        assertEquals("Click fixture", Policy.accessibleLabel("", "Click fixture", "hint"))
        assertEquals("Click fixture", Policy.accessibleLabel("  ", "Click fixture", null))
        assertEquals("Accessible description", Policy.accessibleLabel("Accessible description", "text", "hint"))
        assertEquals("Search", Policy.accessibleLabel(null, "", "Search"))
        assertEquals("", Policy.accessibleLabel(null, " ", null))
        assertEquals(512, Policy.accessibleLabel(null, "x".repeat(600), null).length)
    }
    @Test fun consentSelectionClearsOnlyStaleConsentErrors() {
        assertEquals("Authorization withdrawn; remote control stopped", Policy.consentStatus(false,"Connected"))
        assertEquals("Authorization selected. Tap Enable remote control when permissions are ready.", Policy.consentStatus(true,"Explicit authorization checkbox is required"))
        assertEquals("Broker unavailable", Policy.consentStatus(true,"Broker unavailable"))
    }
    @Test fun controlRequiresConsentAndExactAllowlist() {
        assertFalse(Policy.authorized(false,setOf("org.example.target"),"org.example.target","own.app"))
        assertFalse(Policy.authorized(true,setOf("org.example.target"),"org.example.target.other","own.app"))
        assertFalse(Policy.authorized(true,setOf("own.app"),"own.app","own.app"))
        assertTrue(Policy.authorized(true,setOf("org.example.target"),"org.example.target","own.app"))
    }
    @Test fun approvalIsBoundToOneRequestAndExpires() {
        assertTrue(Policy.canDecide("one","one","pending",2000,1000))
        assertFalse(Policy.canDecide("one","other","pending",2000,1000))
        assertFalse(Policy.canDecide("one","one","approved",2000,1000))
        assertFalse(Policy.canDecide("one","one","denied",2000,1000))
        assertFalse(Policy.canDecide("one","one","pending",1000,1000))
    }
    @Test fun onlyHttpsOrLoopbackOrigins() {
        assertEquals("https://broker.example",Policy.origin("https://broker.example/"))
        assertEquals("http://127.0.0.1:8766",Policy.origin("http://127.0.0.1:8766"))
        for (url in listOf("http://broker.example","https://name:secret@broker.example","https://broker.example/api","https://broker.example?token=secret","file:///tmp/x")) {
            assertThrows(IllegalArgumentException::class.java) { Policy.origin(url) }
        }
    }
    @Test fun packageWildcardsAndArbitraryOperationsAreAbsent() {
        assertEquals(setOf("org.example.one","org.example.two"),Policy.packages("org.example.one\norg.example.two"))
        assertThrows(IllegalArgumentException::class.java) { Policy.packages("org.example.*") }
        assertFalse("eval" in Policy.operations)
        assertFalse("shell" in Policy.operations)
        assertFalse("screenshot" in Policy.operations)
    }
    @Test fun permanentApprovalNeedsConsentAllowlistAndOwnerChoice() {
        val allowed = setOf("org.mozilla.fenix", "com.example.mail")
        assertTrue(Policy.alwaysApproves(true, allowed, setOf("org.mozilla.fenix"), "org.mozilla.fenix", "own.app"))
        assertFalse(Policy.alwaysApproves(false, allowed, setOf("org.mozilla.fenix"), "org.mozilla.fenix", "own.app"))
        assertFalse(Policy.alwaysApproves(true, allowed, setOf("org.mozilla.fenix"), "com.example.mail", "own.app"))
        assertFalse(Policy.alwaysApproves(true, setOf("com.example.mail"), setOf("org.mozilla.fenix"), "org.mozilla.fenix", "own.app"))
        assertFalse(Policy.alwaysApproves(true, setOf("own.app"), setOf("own.app"), "own.app", "own.app"))
    }
    @Test fun splitScreenVisibilityIsEnoughWithoutFocus() {
        // The target is evaluated by its visible window, not by the focused pane.
        assertTrue(Policy.approvedContext(true, true, setOf("org.mozilla.fenix"), "org.mozilla.fenix", "org.mozilla.fenix", "own.app", 2000, 1000))
        assertFalse(Policy.approvedContext(true, true, setOf("org.mozilla.fenix"), "org.mozilla.fenix", "", "own.app", 2000, 1000))
    }
    @Test fun tapPointUsesVisibleCentreAndRefusesCoveredPoints() {
        val window = Policy.Window(1, 5, Policy.Box(0, 0, 1000, 2000))
        assertEquals(Pair(150, 60), Policy.tapPoint(Policy.Box(100, 40, 200, 80), window, listOf(window)))
        // Partly off-window: centre of the visible part only.
        assertEquals(Pair(950, 60), Policy.tapPoint(Policy.Box(900, 40, 1200, 80), window, listOf(window)))
        assertNull(Policy.tapPoint(Policy.Box(1100, 40, 1200, 80), window, listOf(window)))
        val shade = Policy.Window(2, 9, Policy.Box(0, 0, 1000, 300))
        assertNull(Policy.tapPoint(Policy.Box(100, 40, 200, 80), window, listOf(window, shade)))
        val below = Policy.Window(3, 1, Policy.Box(0, 0, 1000, 300))
        assertEquals(Pair(150, 60), Policy.tapPoint(Policy.Box(100, 40, 200, 80), window, listOf(window, below)))
    }
    @Test fun onlyHigherWindowsShowingContentAtThePointBlockTaps() {
        val point = Pair(150, 60)
        // OnePlus Open Canvas: a full-screen host window with an empty, unlabelled root.
        assertFalse(Policy.blocks(point, listOf(Policy.Content(Policy.Box(0, 0, 3392, 2400), true, false, false))))
        assertFalse(Policy.blocks(point, emptyList()))
        // Its drag handle elsewhere does not block this point.
        assertFalse(Policy.blocks(point, listOf(Policy.Content(Policy.Box(1600, 0, 1800, 40), true, true, true))))
        // A dialog button or labelled text at the point blocks; invisible nodes do not.
        assertTrue(Policy.blocks(point, listOf(Policy.Content(Policy.Box(100, 40, 200, 80), true, true, false))))
        assertTrue(Policy.blocks(point, listOf(Policy.Content(Policy.Box(0, 0, 1000, 300), true, false, true))))
        assertFalse(Policy.blocks(point, listOf(Policy.Content(Policy.Box(0, 0, 1000, 300), false, true, true))))
        // An unreadable window still blocks.
        assertTrue(Policy.blocks(point, null))
    }
    @Test fun recognisesKeyboardEnterKeysOnly() {
        assertTrue(Policy.isEnterKey("Enter", null))
        assertTrue(Policy.isEnterKey("Cerca", null))
        assertTrue(Policy.isEnterKey("", "com.google.android.inputmethod.latin:id/key_pos_ime_action"))
        assertFalse(Policy.isEnterKey("e", "com.google.android.inputmethod.latin:id/key_pos_0_4"))
        assertFalse(Policy.isEnterKey("Spazio", null))
        assertFalse(Policy.isEnterKey("Search settings", null))
        assertTrue(Policy.isEnterKey("Tasto Invio", null))
        assertTrue(Policy.isEnterKey("Enter key", null))
        assertTrue(Policy.isEnterKey("", "com.oplus.keyboard:id/key_enter_icon"))
    }
    @Test fun verificationReportsObservableEvidenceOnly() {
        val before = Policy.Observation("w1", "t1", "false:false", "old")
        assertEquals(Policy.Verdict(true, "value_matches"), Policy.verify("fill", before, before.copy(targetText = "new"), "new"))
        assertEquals(Policy.Verdict(false, "value_differs"), Policy.verify("fill", before, before, "new"))
        assertEquals(Policy.Verdict(true, "window_changed"), Policy.verify("click", before, before.copy(windows = "w2"), null))
        assertEquals(Policy.Verdict(true, "target_state_changed"), Policy.verify("click", before, before.copy(targetState = "true:false"), null))
        assertEquals(Policy.Verdict(true, "screen_changed"), Policy.verify("scroll", before, before.copy(tree = "t2"), null))
        assertEquals(Policy.Verdict(false, "no_visible_change"), Policy.verify("click", before, before, null))
        assertEquals(Policy.Verdict(false, "observation_unavailable"), Policy.verify("click", before, null, null))
    }
    @Test fun foregroundIsTheOnlyNewOperation() {
        assertEquals(setOf("capabilities", "read", "locate", "inspect", "click", "fill", "back", "scroll", "foreground", "press", "batch"), Policy.operations)
        assertFalse("foreground" in Policy.writes)
        assertFalse("batch" in Policy.writes)
        assertTrue(Policy.batchNeedsApproval(listOf("read", "click")))
        assertFalse(Policy.batchNeedsApproval(listOf("read", "locate", "inspect")))
        assertTrue(Policy.validPackage("org.mozilla.fenix"))
        assertFalse(Policy.validPackage("org.mozilla.fenix;rm"))
    }
    @Test fun transparentMultiWindowHostsOnlyBlockAtSmallInteractiveControls() {
        val point = Pair(150, 60)
        val openCanvas = Policy.Window(10, 9, Policy.Box(0, 0, 3392, 2400), type = 1, packageName = "com.oplus.pscanvas", focused = false)
        assertTrue(Policy.isTransparentOverlayHost(openCanvas))
        // Unreadable root on OpenCanvas does not block app taps underneath.
        assertFalse(Policy.blocks(point, null, openCanvas))
        // Full-screen pass-through wrapper (>80% area) does not block even if interactive.
        assertFalse(Policy.blocks(point, listOf(Policy.Content(Policy.Box(0, 0, 3392, 2400), true, true, false)), openCanvas))
        // Small drag handle does not block at app area, but blocks at handle coords.
        val handle = listOf(Policy.Content(Policy.Box(1600, 0, 1800, 40), true, true, true))
        assertFalse(Policy.blocks(point, handle, openCanvas))
        assertTrue(Policy.blocks(Pair(1700, 20), handle, openCanvas))
        // Split-screen divider / accessibility overlay when unfocused behave the same; focused or real IME/shade still block.
        val divider = Policy.Window(11, 9, Policy.Box(0, 0, 1000, 2000), type = 5, packageName = "com.android.systemui", focused = false)
        assertTrue(Policy.isTransparentOverlayHost(divider))
        assertFalse(Policy.blocks(point, null, divider))
        val ime = Policy.Window(12, 9, Policy.Box(0, 1200, 1000, 2000), type = 2, packageName = "com.google.android.inputmethod.latin", focused = false)
        assertFalse(Policy.isTransparentOverlayHost(ime))
        assertTrue(Policy.blocks(Pair(500, 1500), null, ime))
        val dialog = Policy.Window(13, 9, Policy.Box(100, 100, 900, 900), type = 1, packageName = "com.android.systemui", focused = true)
        assertFalse(Policy.isTransparentOverlayHost(dialog))
        assertTrue(Policy.blocks(Pair(500, 500), null, dialog))
    }
    @Test fun scrollSwipePointsComputeSafeDirectionalCoordinates() {
        val box = Policy.Box(0, 0, 1000, 2000)
        assertEquals(Pair(Pair(500, 1500), Pair(500, 500)), Policy.scrollSwipePoints(box, "down", 0.5))
        assertEquals(Pair(Pair(500, 500), Pair(500, 1500)), Policy.scrollSwipePoints(box, "up", 0.5))
        assertEquals(Pair(Pair(750, 1000), Pair(250, 1000)), Policy.scrollSwipePoints(box, "right", 0.5))
        assertEquals(Pair(Pair(250, 1000), Pair(750, 1000)), Policy.scrollSwipePoints(box, "left", 0.5))
        assertNull(Policy.scrollSwipePoints(Policy.Box(0, 0, 0, 100), "down", 0.5))
        assertNull(Policy.scrollSwipePoints(box, "diagonal", 0.5))
    }
    @Test fun coveringFiltersByDisplayIdAndTreatsWindowControlAsOccludingChrome() {
        val target0 = Policy.Window(1, 5, Policy.Box(0, 0, 1000, 2000), displayId = 0)
        val otherDisplay = Policy.Window(2, 10, Policy.Box(0, 0, 1000, 2000), displayId = 1)
        assertTrue(Policy.covering(Pair(500, 500), target0, listOf(target0, otherDisplay)).isEmpty())
        val target1 = Policy.Window(3, 5, Policy.Box(0, 0, 1000, 2000), displayId = 1)
        assertEquals(listOf(otherDisplay), Policy.covering(Pair(500, 500), target1, listOf(target1, otherDisplay)))
        val chrome = Policy.Window(4, 9, Policy.Box(0, 0, 1000, 80), type = Policy.TYPE_WINDOW_CONTROL, displayId = 0)
        assertTrue(Policy.isOccludingChrome(chrome))
        assertFalse(Policy.isTransparentOverlayHost(chrome))
        assertTrue(Policy.blocks(Pair(500, 40), emptyList(), chrome))
        assertFalse(Policy.blocks(Pair(500, 100), emptyList(), chrome))
    }
    @Test fun bestUnobstructedPointPicksLargestSubRectWhenCentreCovered() {
        val window = Policy.Window(1, 5, Policy.Box(0, 0, 1000, 2000))
        val node = Policy.Box(100, 100, 300, 200)
        // Uncovered: returns geometric centre.
        assertEquals(Pair(200, 150), Policy.bestUnobstructedPoint(node, window, emptyList()))
        // Partial overlay covers the centre (200, 150) and left half (100..220), leaving 220..300 x 100..200 (80x100).
        val leftOverlay = Policy.Box(100, 100, 220, 200)
        assertEquals(Pair(260, 150), Policy.bestUnobstructedPoint(node, window, listOf(leftOverlay)))
        // Tiny 4x100 sliver (< 8px wide) is rejected.
        val almostFull = Policy.Box(100, 100, 296, 200)
        assertNull(Policy.bestUnobstructedPoint(node, window, listOf(almostFull)))
    }
    @Test fun isMicroTargetDetectsSub12DpControls() {
        assertTrue(Policy.isMicroTarget(Policy.Box(0, 0, 10, 10), 1.0f))
        assertTrue(Policy.isMicroTarget(Policy.Box(0, 0, 20, 20), 2.0f))
        assertFalse(Policy.isMicroTarget(Policy.Box(0, 0, 12, 12), 1.0f))
        assertFalse(Policy.isMicroTarget(Policy.Box(0, 0, 48, 48), 3.0f))
    }
}
