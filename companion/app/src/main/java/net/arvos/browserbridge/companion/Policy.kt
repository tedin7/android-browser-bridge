package net.arvos.browserbridge.companion

import java.net.URI

/** Pure policy functions: no Android context and no implicit target authority. */
object Policy {
    val operations = setOf("capabilities", "read", "locate", "inspect", "click", "fill", "back", "scroll", "foreground", "press", "batch")
    val writes = setOf("click", "fill", "scroll", "back", "press")
    fun batchNeedsApproval(stepOps: Iterable<String>): Boolean = stepOps.any { it in writes }
    private val packageName = Regex("[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*)+")
    fun validPackage(value: String): Boolean = value.length <= 255 && packageName.matches(value)
    fun packages(text: String): Set<String> {
        val values = text.split(Regex("[\\s,]+" )).filter { it.isNotBlank() }.toSet()
        require(values.size <= 64 && values.all { validPackage(it) }) { "Enter at most 64 exact Android package names." }
        return values
    }
    fun origin(value: String): String {
        val uri = URI(value)
        require(uri.userInfo == null && uri.fragment == null && uri.query == null && uri.path in listOf("", "/")) { "The broker URL must be an origin without credentials, query or path." }
        require(uri.host != null && uri.port in -1..65535 && uri.port != 0) { "Invalid broker address." }
        require(uri.scheme == "https" || (uri.scheme == "http" && uri.host in setOf("127.0.0.1", "localhost"))) { "Use HTTPS, or local http://127.0.0.1." }
        return value.trimEnd('/')
    }
    fun authorized(enabled: Boolean, allowed: Set<String>, target: String, ownPackage: String): Boolean =
        enabled && target in allowed && target != ownPackage
    /** Permanent per-app approval chosen locally by the owner; it never extends the allowlist. */
    fun alwaysApproves(enabled: Boolean, allowed: Set<String>, always: Set<String>, target: String, ownPackage: String): Boolean =
        authorized(enabled, allowed, target, ownPackage) && target in always
    fun canDecide(pendingId: String, requestId: String, decision: String, expiresAt: Long, now: Long): Boolean =
        pendingId == requestId && decision == "pending" && expiresAt > now
    fun consentStatus(checked: Boolean, previous: String): String = when {
        !checked -> "Authorization withdrawn; remote control stopped"
        previous in setOf("Explicit authorization checkbox is required", "Read and enable the authorization checkbox first", "Authorization withdrawn; remote control stopped") ->
            "Authorization selected. Tap Enable remote control when permissions are ready."
        else -> previous
    }
    fun focusDeadline(expiresAt: Long, approvedAt: Long): Long = minOf(expiresAt, approvedAt + 5000)
    /** The approved app must still own a visible window; keyboard focus is not required (split screen). */
    fun approvedContext(enabled: Boolean, sameConnection: Boolean, allowed: Set<String>,
                        target: String, visibleTarget: String, ownPackage: String, expiresAt: Long, now: Long): Boolean =
        sameConnection && expiresAt > now && visibleTarget == target && authorized(enabled, allowed, visibleTarget, ownPackage)
    /** Labels and resource ids of a keyboard's action key (enter, search, go, done, send, next). */
    private val enterWords = setOf("enter", "invio", "search", "cerca", "go", "vai", "done", "fine", "send", "invia", "next", "avanti", "return", "↵", "⏎")
    fun isEnterKey(label: String, viewId: String?): Boolean {
        val id = viewId?.substringAfter(":id/")?.lowercase() ?: ""
        // Whole words only: "Tasto Invio" and "Enter key" match, "Search settings" does not.
        val words = label.trim().lowercase().split(Regex("[^\\p{L}↵⏎]+")).filter { it.isNotEmpty() }
        val keyWords = words.filterNot { it in setOf("key", "tasto", "button", "pulsante") }
        return (keyWords.size == 1 && keyWords.single() in enterWords) || id.contains("ime_action") || id.contains("enter") || id.contains("action_key")
    }
    fun accessibleLabel(description: CharSequence?, text: CharSequence?, hint: CharSequence?): String =
        sequenceOf(description, text, hint).mapNotNull { it?.toString() }
            .firstOrNull { it.isNotBlank() }?.take(512) ?: ""
    fun bounded(value: Int, minimum: Int, maximum: Int): Int = value.coerceIn(minimum, maximum)

    data class Box(val left: Int, val top: Int, val right: Int, val bottom: Int) {
        val empty get() = right <= left || bottom <= top
        fun contains(x: Int, y: Int) = x in left until right && y in top until bottom
        fun intersect(other: Box) = Box(maxOf(left, other.left), maxOf(top, other.top), minOf(right, other.right), minOf(bottom, other.bottom))
    }
    data class Window(
        val id: Int,
        val layer: Int,
        val bounds: Box,
        val type: Int = 1,
        val packageName: String = "",
        val focused: Boolean = false,
        val active: Boolean = false,
        val displayId: Int = 0
    )
    private val transparentOverlayHosts = setOf("com.oplus.pscanvas", "com.coloros.pscanvas", "com.oplus.exsystemservice")
    private const val TYPE_ACCESSIBILITY_OVERLAY = 4
    private const val TYPE_SPLIT_SCREEN_DIVIDER = 5
    const val TYPE_WINDOW_CONTROL = 6
    fun isTransparentOverlayHost(window: Window): Boolean =
        (window.packageName in transparentOverlayHosts ||
            window.type == TYPE_ACCESSIBILITY_OVERLAY ||
            window.type == TYPE_SPLIT_SCREEN_DIVIDER) && !window.focused
    fun isOccludingChrome(window: Window): Boolean = window.type == TYPE_WINDOW_CONTROL
    fun tapCentre(node: Box, target: Window): Pair<Int, Int>? {
        val visible = node.intersect(target.bounds)
        if (visible.empty) return null
        return Pair(visible.left + (visible.right - visible.left) / 2, visible.top + (visible.bottom - visible.top) / 2)
    }
    fun covering(point: Pair<Int, Int>, target: Window, others: List<Window>): List<Window> =
        others.filter { it.id != target.id && it.displayId == target.displayId && it.layer > target.layer && it.bounds.contains(point.first, point.second) }
    /** One node of a higher window's accessibility tree, reduced to what decides occlusion. */
    data class Content(val bounds: Box, val visible: Boolean, val interactive: Boolean, val labelled: Boolean)
    /**
     * A higher window blocks a tap only when it shows something at that point. Transparent
     * full-screen hosts such as OnePlus Open Canvas expose no labelled or interactive node there;
     * a dialog, shade, keyboard or bubble does. A window whose tree cannot be read still blocks.
     */
    fun blocks(point: Pair<Int, Int>, nodes: List<Content>?): Boolean =
        nodes == null || nodes.any { it.visible && (it.interactive || it.labelled) && it.bounds.contains(point.first, point.second) }
    fun blocks(point: Pair<Int, Int>, nodes: List<Content>?, window: Window?): Boolean {
        if (window != null && isOccludingChrome(window)) return window.bounds.contains(point.first, point.second)
        if (window == null || !isTransparentOverlayHost(window)) return blocks(point, nodes)
        if (nodes == null) return false
        val winArea = (window.bounds.right - window.bounds.left).toLong() * (window.bounds.bottom - window.bounds.top).toLong()
        return nodes.any { node ->
            if (!node.visible || !node.interactive || !node.bounds.contains(point.first, point.second)) return@any false
            val nodeArea = (node.bounds.right - node.bounds.left).toLong() * (node.bounds.bottom - node.bounds.top).toLong()
            val fullWindowWrapper = winArea > 0 && nodeArea * 5 > winArea * 4
            !fullWindowWrapper
        }
    }
    /**
     * Returns the centre of [node] clipped to [target] if unobstructed, or the centre of the
     * largest remaining unobstructed sub-rectangle (at least 8x8 px) after subtracting [occluders].
     */
    fun bestUnobstructedPoint(node: Box, target: Window, occluders: List<Box>): Pair<Int, Int>? {
        val visible = node.intersect(target.bounds)
        if (visible.empty) return null
        val centre = Pair(visible.left + (visible.right - visible.left) / 2, visible.top + (visible.bottom - visible.top) / 2)
        if (occluders.none { !it.empty && it.contains(centre.first, centre.second) }) return centre
        var rects = listOf(visible)
        for (occ in occluders) {
            if (occ.empty) continue
            val next = mutableListOf<Box>()
            for (r in rects) {
                val inter = r.intersect(occ)
                if (inter.empty) {
                    next.add(r)
                } else {
                    if (inter.top > r.top) next.add(Box(r.left, r.top, r.right, inter.top))
                    if (inter.bottom < r.bottom) next.add(Box(r.left, inter.bottom, r.right, r.bottom))
                    if (inter.left > r.left) next.add(Box(r.left, inter.top, inter.left, inter.bottom))
                    if (inter.right < r.right) next.add(Box(inter.right, inter.top, r.right, inter.bottom))
                }
            }
            rects = next
            if (rects.isEmpty()) return null
        }
        val best = rects.filter { (it.right - it.left) >= 8 && (it.bottom - it.top) >= 8 }
            .maxByOrNull { (it.right - it.left).toLong() * (it.bottom - it.top).toLong() }
            ?: return null
        return Pair(best.left + (best.right - best.left) / 2, best.top + (best.bottom - best.top) / 2)
    }
    /** True when [bounds] is smaller than 12dp x 12dp (likely a micro-honeypot or invisible spacer). */
    fun isMicroTarget(bounds: Box, density: Float): Boolean {
        val safeDensity = if (density.isFinite() && density > 0f) density else 1f
        val minPx = 12f * safeDensity
        return (bounds.right - bounds.left) < minPx || (bounds.bottom - bounds.top) < minPx
    }
    /** Start and end points for a directional swipe gesture inside [bounds]. */
    fun scrollSwipePoints(bounds: Box, direction: String, distanceFraction: Double = 0.5): Pair<Pair<Int, Int>, Pair<Int, Int>>? {
        if (bounds.empty) return null
        val fraction = distanceFraction.coerceIn(0.1, 0.9)
        val cx = bounds.left + (bounds.right - bounds.left) / 2
        val cy = bounds.top + (bounds.bottom - bounds.top) / 2
        val halfSpanX = ((bounds.right - bounds.left) * fraction / 2.0).toInt().coerceAtLeast(1)
        val halfSpanY = ((bounds.bottom - bounds.top) * fraction / 2.0).toInt().coerceAtLeast(1)
        fun clampX(x: Int) = x.coerceIn(bounds.left, (bounds.right - 1).coerceAtLeast(bounds.left))
        fun clampY(y: Int) = y.coerceIn(bounds.top, (bounds.bottom - 1).coerceAtLeast(bounds.top))
        return when (direction) {
            "down" -> Pair(Pair(cx, clampY(cy + halfSpanY)), Pair(cx, clampY(cy - halfSpanY)))
            "up" -> Pair(Pair(cx, clampY(cy - halfSpanY)), Pair(cx, clampY(cy + halfSpanY)))
            "right" -> Pair(Pair(clampX(cx + halfSpanX), cy), Pair(clampX(cx - halfSpanX), cy))
            "left" -> Pair(Pair(clampX(cx - halfSpanX), cy), Pair(clampX(cx + halfSpanX), cy))
            else -> null
        }
    }
    /**
     * Tap point for a control without a clickable ancestor: the centre of the part of the
     * control inside its own window, refused when any higher window covers that point.
     */
    fun tapPoint(node: Box, target: Window, others: List<Window>): Pair<Int, Int>? {
        val point = tapCentre(node, target) ?: return null
        return if (covering(point, target, others).isEmpty()) point else null
    }

    /** Observable UI evidence after a write; never a claim about application semantics. */
    data class Observation(val windows: String, val tree: String, val targetState: String?, val targetText: String?)
    data class Verdict(val verified: Boolean, val effect: String)
    fun verify(operation: String, before: Observation, after: Observation?, value: String?): Verdict = when {
        after == null -> Verdict(false, "observation_unavailable")
        operation == "fill" -> if (after.targetText == value) Verdict(true, "value_matches") else Verdict(false, "value_differs")
        before.windows != after.windows -> Verdict(true, "window_changed")
        before.targetState != null && after.targetState != null && before.targetState != after.targetState -> Verdict(true, "target_state_changed")
        before.tree != after.tree -> Verdict(true, "screen_changed")
        else -> Verdict(false, "no_visible_change")
    }
}
