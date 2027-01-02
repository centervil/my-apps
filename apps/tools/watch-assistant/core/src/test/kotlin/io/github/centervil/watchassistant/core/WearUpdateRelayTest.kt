package io.github.centervil.watchassistant.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WearUpdateRelayTest {
    private val sha = "a".repeat(64)

    @Test
    fun newerOfferIsAccepted() {
        val offer = WearUpdateOffer("0.7.4", sha, 1_000_000)
        assertNull(WearUpdateOfferPolicy.rejectionReason(offer, "0.7.3"))
    }

    @Test
    fun sameOrOlderVersionIsRejected() {
        assertEquals(
            "not_newer",
            WearUpdateOfferPolicy.rejectionReason(WearUpdateOffer("0.7.3", sha, 10), "0.7.3"),
        )
        assertEquals(
            "not_newer",
            WearUpdateOfferPolicy.rejectionReason(WearUpdateOffer("0.7.2", sha, 10), "0.7.3"),
        )
    }

    @Test
    fun malformedOfferIsRejected() {
        assertEquals(
            "bad_version",
            WearUpdateOfferPolicy.rejectionReason(WearUpdateOffer("x", sha, 10), "0.7.3"),
        )
        assertEquals(
            "bad_sha256",
            WearUpdateOfferPolicy.rejectionReason(WearUpdateOffer("0.7.4", "zz", 10), "0.7.3"),
        )
        assertEquals(
            "bad_size",
            WearUpdateOfferPolicy.rejectionReason(WearUpdateOffer("0.7.4", sha, 0), "0.7.3"),
        )
        assertEquals(
            "bad_size",
            WearUpdateOfferPolicy.rejectionReason(
                WearUpdateOffer("0.7.4", sha, WearUpdateRelayProtocol.MAX_APK_BYTES + 1),
                "0.7.3",
            ),
        )
    }

    @Test
    fun sha256ComparisonIsCaseInsensitive() {
        assertTrue(WearUpdateOfferPolicy.sha256Matches(sha.uppercase(), sha))
        assertFalse(WearUpdateOfferPolicy.sha256Matches(sha, "b".repeat(64)))
    }
}
